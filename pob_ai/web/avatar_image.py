"""사용자 프로필 아바타 이미지 검증, 정사각형 크롭 및 WebP 정규화 모듈."""

from __future__ import annotations

import io
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_AVATAR_UPLOAD_BYTES = 2 * 1024 * 1024
# multipart 바디 경계·필드 헤더 여유분을 포함한 요청 본문 상한
MAX_AVATAR_REQUEST_BYTES = MAX_AVATAR_UPLOAD_BYTES + 64 * 1024
AVATAR_SIZE = 256
MAX_AVATAR_PIXELS = 16_000_000
MAX_AVATAR_DIMENSION = 8192
ALLOWED_AVATAR_FORMATS = frozenset({"JPEG", "PNG", "WEBP", "GIF"})


class AvatarImageError(ValueError):
    """업로드된 프로필 이미지 검증 실패(HTTP 상태 코드·기계 판독 코드 포함)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = "invalid_avatar",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def normalize_avatar_image(raw: bytes) -> bytes:
    """업로드 바이트를 디코딩·검증하고 256x256 정사각형 WebP로 안전하게 재인코딩한다."""
    if not raw:
        raise AvatarImageError(
            "이미지 파일이 비어 있습니다", status_code=400, code="empty_avatar"
        )
    if len(raw) > MAX_AVATAR_UPLOAD_BYTES:
        raise AvatarImageError(
            "프로필 이미지는 최대 2MB까지 업로드할 수 있습니다",
            status_code=413,
            code="avatar_too_large",
        )

    # PIL 전역 설정을 오염시키지 않기 위해 Image.open 직후 크기 검증 + DecompressionBombError 포착을 사용한다.
    try:
        with Image.open(io.BytesIO(raw)) as img:
            fmt = (img.format or "").upper()
            if fmt not in ALLOWED_AVATAR_FORMATS:
                raise AvatarImageError(
                    "PNG, JPG, WebP 또는 GIF 이미지 파일만 업로드할 수 있습니다",
                    status_code=400,
                    code="unsupported_avatar_format",
                )
            width, height = img.size
            if (
                width <= 0
                or height <= 0
                or width > MAX_AVATAR_DIMENSION
                or height > MAX_AVATAR_DIMENSION
                or (width * height) > MAX_AVATAR_PIXELS
            ):
                raise AvatarImageError(
                    "이미지 해상도가 너무 큽니다 (최대 8192px / 1600만 화소)",
                    status_code=400,
                    code="avatar_dimensions_too_large",
                )

            # 애니메이션 GIF/WebP는 첫 프레임만 정적 아바타로 추출한다.
            if getattr(img, "is_animated", False):
                img.seek(0)

            transposed = ImageOps.exif_transpose(img)
            rgba = transposed.convert("RGBA") if transposed.mode != "RGBA" else transposed

            rw, rh = rgba.size
            side = min(rw, rh)
            left = (rw - side) // 2
            top = (rh - side) // 2
            cropped = rgba.crop((left, top, left + side, top + side))
            resized = cropped.resize(
                (AVATAR_SIZE, AVATAR_SIZE), Image.Resampling.LANCZOS
            )

            out = io.BytesIO()
            # EXIF/ICC/XMP 등 메타데이터를 남기지 않고 순수 픽셀 데이터만 WebP로 인코딩한다.
            resized.save(out, format="WEBP", quality=86, method=4)
            return out.getvalue()
    except AvatarImageError:
        raise
    except Image.DecompressionBombError as exc:
        raise AvatarImageError(
            "이미지 해상도가 너무 큽니다 (최대 8192px / 1600만 화소)",
            status_code=400,
            code="avatar_dimensions_too_large",
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise AvatarImageError(
            "올바른 이미지 파일이 아닙니다",
            status_code=400,
            code="invalid_avatar",
        ) from exc
