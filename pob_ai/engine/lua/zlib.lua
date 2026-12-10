-- pob_ai engine bridge: real zlib for the headless engine.
--
-- SimpleGraphic provides Inflate/Deflate to the desktop app. The headless definitions in
-- src/_SimpleGraphic.def.lua are stubs that return "", so this module binds real zlib through LuaJIT's FFI.
-- Windows uses the PoB runtime's zlib1.dll that the Python host loaded by path. Linux uses system zlib.
local ffi = require("ffi")

ffi.cdef [[
typedef struct pob_ai_z_stream {
	const unsigned char *next_in;
	unsigned int avail_in;
	unsigned long total_in;
	unsigned char *next_out;
	unsigned int avail_out;
	unsigned long total_out;
	const char *msg;
	void *state;
	void *zalloc;
	void *zfree;
	void *opaque;
	int data_type;
	unsigned long adler;
	unsigned long reserved;
} pob_ai_z_stream;
const char *zlibVersion(void);
int inflateInit2_(pob_ai_z_stream *stream, int windowBits, const char *version, int streamSize);
int inflate(pob_ai_z_stream *stream, int flush);
int inflateEnd(pob_ai_z_stream *stream);
int deflateInit2_(pob_ai_z_stream *stream, int level, int method, int windowBits, int memLevel, int strategy, const char *version, int streamSize);
int deflate(pob_ai_z_stream *stream, int flush);
int deflateEnd(pob_ai_z_stream *stream);
unsigned long deflateBound(pob_ai_z_stream *stream, unsigned long sourceLength);
]]

local Z_OK, Z_STREAM_END = 0, 1
local Z_NO_FLUSH, Z_FINISH = 0, 4
local Z_DEFLATED, Z_BEST_COMPRESSION = 8, 9
local MAX_WINDOW_BITS = 15
local DETECT_ZLIB_OR_GZIP = 32
local GZIP_HEADER = 16
local OUTPUT_CHUNK = 262144

local zlib

local function describe(stream, code)
	if stream.msg ~= nil then
		return ffi.string(stream.msg)
	end
	return "zlib error " .. tostring(code)
end

---@param data string DEFLATE data with a zlib or gzip header (detected automatically)
---@return string? inflated
---@return string? errMsg
local function inflate(data)
	if type(data) ~= "string" or #data == 0 then
		return nil, "no data to inflate"
	end
	local stream = ffi.new("pob_ai_z_stream")
	local code = zlib.inflateInit2_(stream, MAX_WINDOW_BITS + DETECT_ZLIB_OR_GZIP, zlib.zlibVersion(), ffi.sizeof(stream))
	if code ~= Z_OK then
		return nil, describe(stream, code)
	end
	stream.next_in = ffi.cast("const unsigned char *", data)
	stream.avail_in = #data
	local buffer = ffi.new("unsigned char[?]", OUTPUT_CHUNK)
	local parts = { }
	repeat
		stream.next_out = buffer
		stream.avail_out = OUTPUT_CHUNK
		code = zlib.inflate(stream, Z_NO_FLUSH)
		if code ~= Z_OK and code ~= Z_STREAM_END then
			local message = describe(stream, code)
			zlib.inflateEnd(stream)
			return nil, message
		end
		parts[#parts + 1] = ffi.string(buffer, OUTPUT_CHUNK - stream.avail_out)
	until code == Z_STREAM_END
	zlib.inflateEnd(stream)
	return table.concat(parts)
end

---@param data string
---@param isGzip boolean? write a gzip header instead of the default zlib header
---@return string? deflated
---@return string? errMsg
local function deflate(data, isGzip)
	if type(data) ~= "string" then
		return nil, "no data to deflate"
	end
	local stream = ffi.new("pob_ai_z_stream")
	local windowBits = MAX_WINDOW_BITS + (isGzip and GZIP_HEADER or 0)
	local code = zlib.deflateInit2_(stream, Z_BEST_COMPRESSION, Z_DEFLATED, windowBits, 8, 0, zlib.zlibVersion(), ffi.sizeof(stream))
	if code ~= Z_OK then
		return nil, describe(stream, code)
	end
	local capacity = tonumber(zlib.deflateBound(stream, #data))
	local buffer = ffi.new("unsigned char[?]", capacity)
	stream.next_in = ffi.cast("const unsigned char *", data)
	stream.avail_in = #data
	stream.next_out = buffer
	stream.avail_out = capacity
	code = zlib.deflate(stream, Z_FINISH)
	if code ~= Z_STREAM_END then
		local message = describe(stream, code)
		zlib.deflateEnd(stream)
		return nil, message
	end
	local deflated = ffi.string(buffer, capacity - stream.avail_out)
	zlib.deflateEnd(stream)
	return deflated
end

local M = { }

--- Replace the headless Inflate/Deflate stubs with working implementations.
function M.install()
	zlib = ffi.load(ffi.os == "Windows" and "zlib1" or "libz.so.1")
	Inflate = inflate
	Deflate = deflate
end

return M
