using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

namespace FEBuilderGBA
{
    internal static class LinearRomRebuild
    {
        const uint Bus = RomAddressSpace.Base;
        const int High = RomAddressSpace.StandardSize;
        const int Limit = RomAddressSpace.LinearSize;
        const string Magic = "FEB-LINEAR64-1\n";
        // Portraits, texts, chapters, battle terrains and song entries in each fingerprinted original.
        static readonly Dictionary<string, int[]> Profiles = new Dictionary<string, int[]> {
            {"e62288883544705b18f1a0753896fdd865a628fb4589135813b16a972a4c1557", new[]{231,3342,45,66,621}},
            {"7ec691a7411864ab51765028156c5b8a3c23a317d23c95fbf07ac201212e25c0", new[]{229,4661,69,106,1000}},
            {"f1200d19771b366b6ead15dec0eee4a7785b538d894c069c36f7592321ee799b", new[]{229,4926,67,106,1000}},
            {"44fd343625ab9e6b90f63a80758c15066d526e6873fae91474006314a5ead464", new[]{175,3339,79,115,1000}},
            {"638cda9d9b72657220fbf7e7a500cd3b64d9686c36e8a56fca69d26d13886f2f", new[]{173,3404,79,115,1000}}
        };

        enum Resource { Palette, Text, Miniportrait, Map, BattleTerrain, Portrait, SongHeader }
        sealed class Block
        {
            internal int Start, Size, Target, Equivalent = -1;
            internal Resource Kind;
            internal readonly List<int> Slots = new List<int>();
        }

        static string Digest(byte[] bytes)
        {
            using (SHA256 hash = SHA256.Create())
                return BitConverter.ToString(hash.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
        }

        static InvalidDataException Conflict(int address, string reason, int width = 1, uint? target = null)
        {
            string destination = target.HasValue ? String.Format("0x{0:X8}", target.Value) : "undetermined";
            return new InvalidDataException(String.Format(
                "Cannot relocate: conflict at 0x{0:X8}. {1} Source [0x{0:X8}, 0x{2:X8}); target {3}; operation: rebuild high ROM.",
                Bus + address, reason, Bus + address + width, destination));
        }

        static string RecordDigest(byte[] data, uint used)
        {
            return Digest(Encoding.ASCII.GetBytes(Digest(data) + used.ToString("X8")));
        }

        static bool Equal(byte[] a, int x, byte[] b, int y, int size)
        {
            for (int i = 0; i < size; i++) if (a[x+i] != b[y+i]) return false;
            return true;
        }

        static byte[] Expanded(byte[] source)
        {
            byte[] data = new byte[Limit];
            Buffer.BlockCopy(source, 0, data, 0, source.Length);
            for (int i = source.Length; i < Limit; i++) data[i] = 0xff;
            return data;
        }

        // Walk only the original, fingerprinted decoder tree. Each bit advances the
        // input, even for malformed data. A length is accepted only at a real terminator.
        static int TextSize(ROM vanilla, byte[] data, int start)
        {
            int tree = (int)vanilla.p32(vanilla.RomInfo.mask_pointer);
            int root = (int)vanilla.p32p(vanilla.RomInfo.mask_point_base_pointer);
            int node = root;
            int end = Math.Min(data.Length, start + 65536);
            for (int at = start; at < end; at++)
            {
                for (int bit = 0; bit < 8; bit++)
                {
                    int side = (data[at] >> bit) & 1;
                    int index = BitConverter.ToUInt16(vanilla.Data, node + side*2);
                    node = tree + index*4;
                    uint value = vanilla.u32((uint)node);
                    if ((value & 0x80000000) == 0) continue;
                    if ((value & 255) == 0) return at - start + 1;
                    node = root;
                }
            }
            throw Conflict(start, "No verified Huffman terminator in the available text range.");
        }

        static IEnumerable<int> PointerSlots(ROM vanilla, int[] counts, Resource kind)
        {
            if (kind == Resource.SongHeader)
            {
                int table = (int)vanilla.p32(vanilla.RomInfo.sound_table_pointer);
                for (int i = 0; i < counts[4]; i++) yield return table + i * 8;
                yield break;
            }
            if (kind == Resource.BattleTerrain || kind == Resource.Palette)
            {
                int table = (int)vanilla.p32(vanilla.RomInfo.battle_terrain_pointer);
                int fieldOffset = kind == Resource.BattleTerrain ? 12 : 16;
                for (int i = 0; i < counts[3]; i++) yield return table + i * 24 + fieldOffset;
                if (kind == Resource.BattleTerrain) yield break;
            }
            if (kind == Resource.Map)
            {
                uint chapter = vanilla.p32(vanilla.RomInfo.map_setting_pointer);
                uint plist = vanilla.p32(vanilla.RomInfo.map_map_pointer_pointer);
                var visited = new HashSet<int>();
                for (int i = 0; i < counts[2]; i++, chapter += vanilla.RomInfo.map_setting_datasize)
                {
                    int slot = (int)(plist + 4 * vanilla.u8(chapter + 8));
                    if (visited.Add(slot)) yield return slot;
                }
                yield break;
            }
            bool text = kind == Resource.Text;
            int start = (int)vanilla.p32(text ? vanilla.RomInfo.text_pointer : vanilla.RomInfo.portrait_pointer);
            int stride = text ? 4 : (int)vanilla.RomInfo.portrait_datasize;
            int field = text || kind == Resource.Portrait ? 0 : kind == Resource.Palette ? 8 : 4;
            for (int i = text ? 0 : 1; i < counts[text ? 1 : 0]; i++)
                yield return start + i * stride + field;
        }

        // The editor's preview decoder tolerates malformed backreferences. Moving a
        // changed image needs an exact, self-contained stream with a valid layout.
        static int ImageSize(byte[] data, int start, Resource kind, uint originalLength)
        {
            uint length = LZ77.getUncompressSize(data, (uint)start);
            if (length < 3 || (kind != Resource.Map && length != originalLength))
                throw Conflict(start, "Invalid decompressed image length.");
            int at = start + 4, produced = 0;
            while (produced < length)
            {
                if (at >= data.Length) throw Conflict(start, "Truncated image stream.");
                int flags = data[at++];
                for (int bit = 128; bit > 0 && produced < length; bit >>= 1)
                {
                    if (at >= data.Length) throw Conflict(start, "Truncated image token.");
                    if ((flags & bit) == 0) { at++; produced++; continue; }
                    if (at >= data.Length - 1) throw Conflict(start, "Truncated image backreference.");
                    int token = data[at++] << 8 | data[at++];
                    int count = (token >> 12) + 3;
                    if ((token & 4095) >= produced || produced + count > length)
                        throw Conflict(start, "Invalid image backreference.");
                    produced += count;
                }
            }
            if (kind == Resource.Map)
            {
                byte[] tiles = LZ77.decompress(data, (uint)start);
                if (tiles[0] == 0 || tiles[1] == 0 || 2 + 2 * tiles[0] * tiles[1] != tiles.Length)
                    throw Conflict(start, "Map dimensions disagree with its tile count.");
            }
            return at - start;
        }

        static int SongHeaderSize(byte[] data, int start, byte[] original, int low)
        {
            if (start > data.Length - 8 || low > original.Length - 8 ||
                data[start] == 0 || data[start] > 16 || data[start] != original[low] ||
                data[start+1] != 0 || original[low+1] != 0)
                throw Conflict(start, "Unsupported MP2K track count or pattern block layout.");
            int size = 8 + 4 * data[start];
            if (size > data.Length - start || size > original.Length - low)
                throw Conflict(start, "Truncated MP2K song header.");
            // Priority and reverb are scalars. Preserve every instrument/track dependency
            // until its format and internal references can be reconstructed independently.
            for (int i = 4; i < size; i += 4)
            {
                uint ptr = BitConverter.ToUInt32(data, start + i);
                if (ptr != BitConverter.ToUInt32(original, low + i) || ptr < Bus || ptr >= Bus + original.Length)
                    throw Conflict(start + i, "Unverified MP2K instrument or track pointer.", 4, ptr);
            }
            return size;
        }

        static byte[] Plan(ROM source, ROM vanilla, int[] counts, uint floor, out string report)
        {
            byte[] original = vanilla.Data, input = source.Data;
            if (input.Length <= High || input.Length > Limit || original.Length > input.Length)
                throw new InvalidDataException("Expected a linear project and its unexpanded base.");
            var slots = new HashSet<int>();
            var blocks = new SortedDictionary<int, Block>();
            var palettes = new Dictionary<string,int>();
            foreach (Resource kind in (Resource[])Enum.GetValues(typeof(Resource)))
            {
                bool palette = kind == Resource.Palette, text = kind == Resource.Text;
                foreach (int slot in PointerSlots(vanilla, counts, kind))
                {
                    uint old = vanilla.u32((uint)slot);
                    uint ptr = source.u32((uint)slot);
                    if (old < Bus || old >= Bus + original.Length) continue;
                    int low = (int)(old - Bus);
                    if (palette && low <= original.Length - 32)
                        palettes[Convert.ToBase64String(original, low, 32)] = low;
                    if (ptr == old) continue;
                    if (ptr < Bus + High || ptr >= Bus + input.Length)
                        throw Conflict(slot, "Expected a pointer into the loaded high ROM.", 4, ptr);
                    int start = (int)(ptr - Bus);
                    int size = 32;
                    if (text) size = TextSize(vanilla, input, start);
                    else if (kind == Resource.SongHeader) size = SongHeaderSize(input, start, original, low);
                    else if (kind == Resource.Miniportrait && vanilla.RomInfo.version == 6) size = 512;
                    else if (kind == Resource.Portrait && vanilla.u8((uint)low) != 0x10)
                    {
                        // The stock uncompressed sheet has a 4-byte header and 128 tiles.
                        // Half-body extensions also change palette and mouth layouts.
                        if (start > input.Length - 4 || vanilla.u32((uint)low) != 0x00100400 ||
                            BitConverter.ToUInt32(input, start) != 0x00100400)
                            throw Conflict(start, "Unsupported full portrait header or tile layout.", Math.Min(4,input.Length-start), ptr);
                        size = 4 + 0x1000;
                    }
                    else if (!palette) size = ImageSize(input, start, kind, LZ77.getUncompressSize(original, (uint)low));
                    if (size <= 0 || size > input.Length - start)
                        throw Conflict(slot, "The referenced object crosses the ROM boundary.", 4, ptr);
                    if (!text && (start & 3) != 0)
                        throw Conflict(start, "Unaligned " + kind.ToString() + " resource.", size, ptr);
                    Block block;
                    if (!blocks.TryGetValue(start, out block))
                    {
                        block = new Block { Start=start, Size=size, Kind=kind, Target=start };
                        blocks.Add(start, block);
                    }
                    if (block.Size != size || block.Kind != kind)
                        throw Conflict(slot, "Shared references disagree about the resource type or size.", 4, ptr);
                    if (!palette && size <= original.Length-low && Equal(input, start, original, low, size))
                        block.Equivalent = low;
                    slots.Add(slot);
                    block.Slots.Add(slot);
                }
            }
            for (int i = 0; i < original.Length; i++)
                if (original[i] != input[i] && !slots.Contains(i & ~3))
                    throw Conflict(i, "Unknown low data or code could reference a proposed move.");

            int end = original.Length;
            foreach (Block b in blocks.Values)
            {
                if (b.Start < end) throw Conflict(b.Start, "Two typed resources overlap.", Math.Min(end-b.Start,b.Size), Bus+(uint)b.Start);
                CheckGap(input, end, b.Start, blocks);
                end = b.Start + b.Size;
            }
            CheckGap(input, end, input.Length, blocks);

            // Only evacuated typed storage may be reused. Even an all-FF gap can be reserved.
            var available = new List<Block>();
            var highData = new Dictionary<string,int>();
            var moves = new StringBuilder();
            int moved = 0;
            foreach (Block b in blocks.Values)
            {
                if (b.Start < floor) { b.Target = b.Start; continue; }
                string payload = Convert.ToBase64String(input, b.Start, b.Size);
                string key = b.Kind.ToString() + payload;
                if (b.Equivalent >= 0) b.Target = b.Equivalent;
                else if (!(b.Kind == Resource.Palette && palettes.TryGetValue(payload, out b.Target))
                    && !highData.TryGetValue(key, out b.Target))
                {
                    int index = available.FindIndex(a => a.Size >= b.Size && a.Kind == b.Kind);
                    b.Target = index < 0 ? b.Start : available[index].Start;
                    if (index >= 0) available.RemoveAt(index);
                    highData.Add(key, b.Target);
                }
                if (b.Start == b.Target) continue;
                available.Add(b);
                moved++;
                moves.AppendFormat("0x{0:X8} -> 0x{1:X8} ({2}, {3} bytes, {4} references)\n", Bus+b.Start, Bus+b.Target, b.Kind, b.Size, b.Slots.Count);
            }
            if (moved == 0) throw Conflict((int)Math.Max(floor, High), "No safely relocatable high object was found.");
            byte[] result = Expanded(input);
            foreach (Block b in blocks.Values)
                if (!RomAddressSpace.Contains(Limit, (uint)b.Target, (uint)b.Size))
                    throw Conflict(b.Start, "Proposed destination crosses the ROM boundary.", b.Size, Bus+(uint)b.Target);
            foreach (Block b in blocks.Values)
                if (b.Start != b.Target)
                    for (int i = 0; i < b.Size; i++) result[b.Start+i] = 0xff;
            foreach (Block b in blocks.Values)
            {
                if (b.Target >= High) Buffer.BlockCopy(input, b.Start, result, b.Target, b.Size);
                foreach (int slot in b.Slots) U.write_u32(result, (uint)slot, Bus + (uint)b.Target);
            }
            foreach (Block b in blocks.Values)
                if (!Equal(input, b.Start, result, b.Target, b.Size))
                    throw Conflict(b.Start, "Read-back at the relocation destination differs.", b.Size, Bus+(uint)b.Target);
            report = String.Format("Moved {0} of {1} high objects. Unclaimed ranges preserved.\n{2}", moved, blocks.Count, moves);
            return result;
        }

        static void CheckGap(byte[] input, int start, int end, SortedDictionary<int, Block> blocks)
        {
            for (int i = start; i < end; i++)
            {
                if (input[i] == 0xff) continue;
                int slot = i & ~3;
                if (slot >= start && slot <= end - 4)
                {
                    uint word = BitConverter.ToUInt32(input, slot);
                    foreach (Block b in blocks.Values)
                        if (word >= Bus+b.Start && word < Bus+b.Start+b.Size)
                            throw Conflict(slot, String.Format("Unclassified word 0x{0:X8} points into {1} at 0x{2:X8}. Its target must remain fixed.", word, b.Kind, Bus+b.Start), 4, word);
                }
                throw Conflict(i, "Unclassified extension data may reference any target in 0x0A000000-0x0BFFFFFF.");
            }
        }

        // The linear rebuild record is a self-contained delta against the fingerprinted
        // unmodified base padded with FF. It never contains paths or external commands.
        static void WriteRecord(string path, byte[] vanilla, byte[] candidate, uint used)
        {
            using (var w = new BinaryWriter(new FileStream(path, FileMode.CreateNew, FileAccess.Write)))
            {
                w.Write(Encoding.ASCII.GetBytes(Magic + Digest(vanilla) + RecordDigest(candidate, used)));
                w.Write(used);
                for (int i = 0; i < candidate.Length;)
                {
                    if (candidate[i] == (i < vanilla.Length ? vanilla[i] : 0xff)) { i++; continue; }
                    int start = i++;
                    while (i < candidate.Length && candidate[i] != (i < vanilla.Length ? vanilla[i] : 0xff)) i++;
                    w.Write(start);
                    w.Write(i-start);
                    w.Write(candidate, start, i-start);
                }
            }
        }

        internal static bool IsRecord(string file)
        {
            using (var r = new BinaryReader(File.OpenRead(file)))
                return Encoding.ASCII.GetString(r.ReadBytes(Magic.Length)) == Magic;
        }

        internal static byte[] Replay(string file, byte[] vanilla, out uint used)
        {
            using (var r = new BinaryReader(File.OpenRead(file)))
            {
                string identity = Digest(vanilla);
                if (!Profiles.ContainsKey(identity) || Encoding.ASCII.GetString(r.ReadBytes(Magic.Length + 64)) != Magic + identity)
                    throw new InvalidDataException("Rebuild base fingerprint mismatch.");
                string expected = Encoding.ASCII.GetString(r.ReadBytes(64));
                used = r.ReadUInt32();
                if (used < High || used > Limit) throw new InvalidDataException("Invalid rebuild allocation boundary.");
                byte[] result = Expanded(vanilla);
                int end = 0;
                while (r.BaseStream.Position < r.BaseStream.Length)
                {
                    int start = r.ReadInt32(), count = r.ReadInt32();
                    if (start < end || count <= 0 || start > Limit - count)
                        throw new InvalidDataException("Invalid or overlapping rebuild range.");
                    end = start + count;
                    if (r.Read(result, start, count) != count) throw new EndOfStreamException();
                }
                if (RecordDigest(result, used) != expected) throw new InvalidDataException("Rebuilt ROM digest mismatch.");
                return result;
            }
        }

        internal static void Restore(ROM vanilla, string record, string output)
        {
            foreach (string input in new[]{vanilla.Filename, record})
                if (String.Equals(Path.GetFullPath(input), Path.GetFullPath(output), StringComparison.OrdinalIgnoreCase))
                    throw new IOException("Output would overwrite a rebuild input.");
            uint used;
            byte[] candidate = Replay(record, vanilla.Data, out used);
            RomAddressSpace.Save(output, candidate, used, true);
        }

        internal static string Build(ROM source, string originalPath, string record, uint floor, out string report)
        {
            ROM vanilla = new ROM();
            string version;
            int[] counts;
            if (!File.Exists(originalPath) || !vanilla.Load(originalPath, out version)
                || !Profiles.TryGetValue(Digest(vanilla.Data), out counts)
                || !Equal(source.Data, 0xac, vanilla.Data, 0xac, 6))
                throw new InvalidDataException("Cannot relocate: a matching verified original ROM is required.");
            string output = Path.ChangeExtension(record, ".gba");
            foreach (string dest in new[]{record, output})
                foreach (string input in new[]{source.Filename, originalPath})
                    if (String.Equals(Path.GetFullPath(dest), Path.GetFullPath(input), StringComparison.OrdinalIgnoreCase))
                        throw new IOException("Output would overwrite an input ROM.");
            if (String.Equals(record, output, StringComparison.OrdinalIgnoreCase)) throw new IOException("Output paths coincide.");
            byte[] candidate = Plan(source, vanilla, counts, floor, out report);
            string key = Digest(Encoding.UTF8.GetBytes(Path.GetFullPath(output).ToUpperInvariant()));
            using (Mutex gate = new Mutex(false, "FEB64-Rebuild-" + key))
            {
                try { gate.WaitOne(); } catch (AbandonedMutexException) { }
                try { return Publish(record, output, vanilla.Data, candidate, source.UsedEnd); }
                finally { gate.ReleaseMutex(); }
            }
        }

        static string Publish(string record, string output, byte[] vanilla, byte[] candidate, uint usedEnd)
        {
            string token = "." + Guid.NewGuid().ToString("N");
            string recTemp = record + token, backup = recTemp + ".bak";
            bool publishedRecord = false, completed = false;
            try
            {
                WriteRecord(recTemp, vanilla, candidate, usedEnd);
                uint used;
                byte[] replay = Replay(recTemp, vanilla, out used);
                if (!Equal(candidate, 0, replay, 0, Limit)) throw new IOException("Rebuild record verification failed.");
                if (File.Exists(record)) File.Replace(recTemp, record, backup); else File.Move(recTemp, record);
                publishedRecord = true;
                // Save publishes atomically and binds ownership only to the exact output digest.
                RomAddressSpace.Save(output, replay, used, true);
                completed = true;
                return output;
            }
            finally
            {
                if (!completed && publishedRecord)
                {
                    if (File.Exists(backup)) File.Replace(backup, record, null); else File.Delete(record);
                }
                if (completed && File.Exists(backup)) File.Delete(backup);
                if (File.Exists(recTemp)) File.Delete(recTemp);
            }
        }
    }
}
