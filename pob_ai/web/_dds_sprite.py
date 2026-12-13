"""Expose PoE2's Zstandard-compressed DDS arrays as browser images."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from struct import pack_into, unpack_from
from tempfile import NamedTemporaryFile

from PIL import Image
from zstandard import ZstdDecompressor

_DX10_HEADER_SIZE = 148
_BLOCK_BYTES = {71: 8, 72: 8, 98: 16, 99: 16}  # BC1 and BC7, including sRGB
# PoE2 oils_108_108_RGBA.dds.zst 등 비압축 RGBA8(DXGI 28/29) 텍스처 배열 지원
_RGBA8_FORMATS = {28, 29}
_MAX_SHEET_SIDE = 8192


def _columns(width: int) -> int:
    return max(1, min(16, _MAX_SHEET_SIDE // width))


def sheet_dimensions(width: int, height: int, slice_count: int) -> tuple[int, int]:
    """생성되는 스프라이트 시트 PNG의 전체 (가로, 세로) 픽셀 크기를 반환한다."""
    columns = _columns(width)
    rows = (slice_count + columns - 1) // columns
    return min(columns, slice_count) * width, rows * height


def slice_origin(width: int, height: int, index: int) -> tuple[int, int]:
    """Return the top-left of the 1-based DDS array slice in the generated PNG."""
    row, col = divmod(index - 1, _columns(width))
    return col * width, row * height


@dataclass(frozen=True)
class _DdsArray:
    raw: bytes
    header: bytes | None
    width: int
    height: int
    slice_count: int
    slice_stride: int
    top_size: int

    def open_slice(self, index: int) -> Image.Image:
        if not 1 <= index <= self.slice_count:
            raise ValueError(f"DDS slice {index} is outside 1..{self.slice_count}")
        offset = _DX10_HEADER_SIZE + (index - 1) * self.slice_stride
        if self.header is None:
            # 비압축 RGBA8 슬라이스는 원시 바이트에서 직접 PIL Image로 변환한다.
            return Image.frombytes(
                "RGBA",
                (self.width, self.height),
                self.raw[offset : offset + self.top_size],
            )
        return Image.open(
            BytesIO(self.header + self.raw[offset : offset + self.top_size])
        )


def _read_array(source: Path) -> _DdsArray:
    raw = ZstdDecompressor().decompress(source.read_bytes(), allow_extra_data=False)
    if (
        len(raw) < _DX10_HEADER_SIZE
        or raw[:8] != b"DDS |\x00\x00\x00"
        or raw[84:88] != b"DX10"
    ):
        raise ValueError(f"{source.name} is missing its DDS DX10 header")

    height, width = unpack_from("<II", raw, 12)
    mip_count = max(1, unpack_from("<I", raw, 28)[0])
    pixel_format, resource, flags, slice_count, _ = unpack_from("<IIIII", raw, 128)
    is_block = pixel_format in _BLOCK_BYTES
    is_rgba = pixel_format in _RGBA8_FORMATS
    if (
        not (is_block or is_rgba)
        or resource != 3  # D3D10_RESOURCE_DIMENSION_TEXTURE2D
        or flags
        or not (width and height and slice_count)
        or mip_count > max(width, height).bit_length()
    ):
        raise ValueError(f"{source.name} is not a supported BC1, BC7, or RGBA8 texture array")

    if is_rgba:
        mip_sizes = [
            max(width >> level, 1) * max(height >> level, 1) * 4
            for level in range(mip_count)
        ]
    else:
        block_bytes = _BLOCK_BYTES[pixel_format]
        mip_sizes = [
            ((max(width >> level, 1) + 3) // 4)
            * ((max(height >> level, 1) + 3) // 4)
            * block_bytes
            for level in range(mip_count)
        ]
    slice_stride = sum(mip_sizes)
    if len(raw) != _DX10_HEADER_SIZE + slice_count * slice_stride:
        raise ValueError(
            f"{source.name} pixel data does not match its DDS array header"
        )

    top_size = mip_sizes[0]
    if is_rgba:
        return _DdsArray(
            raw, None, width, height, slice_count, slice_stride, top_size
        )

    # Pillow decodes a standalone DDS image. Preserve the native compression and
    # give it just the base mip of one slice at a time.
    header = bytearray(raw[:_DX10_HEADER_SIZE])
    pack_into("<I", header, 20, top_size)
    pack_into("<I", header, 28, 1)
    pack_into("<I", header, 140, 1)
    return _DdsArray(
        raw, bytes(header), width, height, slice_count, slice_stride, top_size
    )


def _save_atomic(
    image: Image.Image, target: Path, image_format: str, **options: object
) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        dir=target.parent, suffix=target.suffix, delete=False
    ) as output:
        temporary = Path(output.name)
    try:
        image.save(temporary, format=image_format, **options)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def write_sprite_sheet(source: Path, target: Path) -> None:
    """Publish all base-level slices at their native pixel size in one PNG or WebP."""
    array = _read_array(source)
    width, height = array.width, array.height
    columns = _columns(width)
    rows = (array.slice_count + columns - 1) // columns
    sheet_size = min(columns, array.slice_count) * width, rows * height
    if max(sheet_size) > _MAX_SHEET_SIDE:
        raise ValueError(f"{source.name} exceeds the maximum browser sheet dimensions")

    with Image.new("RGBA", sheet_size) as sheet:
        for index in range(1, array.slice_count + 1):
            with array.open_slice(index) as tile:
                sheet.paste(tile, slice_origin(width, height, index))
        if target.suffix.lower() == ".webp":
            _save_atomic(sheet, target, "WEBP", quality=92, method=6)
        else:
            _save_atomic(sheet, target, "PNG")


def write_sprite_slice(source: Path, target: Path, index: int) -> None:
    """Publish a 1-based array slice at native resolution as a lossless WebP."""
    array = _read_array(source)
    with array.open_slice(index) as tile:
        _save_atomic(tile, target, "WEBP", lossless=True, exact=True)
