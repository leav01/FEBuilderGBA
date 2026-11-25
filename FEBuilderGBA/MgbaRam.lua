-- The launcher prepends a private directory for this one emulator process.
local function update()
    local file = io.open(root .. "request", "rb")
    if not file then return end
    local line = file:read("*l") or ""
    local id, mode, address, length = line:match("^(%d+) (%a+) (%d+) (%d+)$")
    local data = file:read("*a")
    file:close()
    os.remove(root .. "request")
    if not id then return end
    local result = ""
    local addr, size = tonumber(address), tonumber(length)
    if mode == "read" and size == 0 then
        result = emu:readRange(0x02000000, 0x40000) .. emu:readRange(0x03000000, 0x8000)
    elseif mode == "write" and size == #data and size > 0 and
        ((addr >= 0x02000000 and addr + size <= 0x02040000) or
         (addr >= 0x03000000 and addr + size <= 0x03008000)) then
        for i = 1, size do emu:write8(addr + i - 1, data:byte(i)) end
        result = string.char(1)
    end
    local name = root .. "reply-" .. id
    local reply = io.open(name .. ".tmp", "wb")
    if reply then
        reply:write(result)
        reply:close()
        os.rename(name .. ".tmp", name)
    end
end
callbacks:add("frame", update)
