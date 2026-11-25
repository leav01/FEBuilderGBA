using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Windows.Forms;
using System.IO;
using System.Text;
using System.Runtime.CompilerServices;

namespace FEBuilderGBA
{
    class EtcCache
    {
        public EtcCache(string type)
        {
            this.Type = type;
            string filename = U.ConfigEtcFilename(this.Type);
            this.Cache = U.LoadTSVResource1(filename, false);
            if (this.Cache.Count <= 0 && File.Exists(filename))
            {//ファイルがあるが読み込めない場合は、no$gba シンボルとして処理する
                LoadSymbolNoDollGBASym(filename);
            }
        }
        protected string Type;
        protected Dictionary<uint, string> Cache;

        internal Dictionary<uint, string> Snapshot()
        {
            return new Dictionary<uint, string>(Cache);
        }

        internal void Restore(Dictionary<uint, string> snapshot)
        {
            Cache = snapshot;
        }

        internal sealed class Changes
        {
            readonly Dictionary<uint,string> before = new Dictionary<uint,string>();
            readonly Dictionary<uint,string> after = new Dictionary<uint,string>();

            internal static Changes Between(Dictionary<uint,string> previous, EtcCache current)
            {
                if (previous == null || current == null) return null;
                var keys = new HashSet<uint>(previous.Keys);
                keys.UnionWith(current.Cache.Keys);
                var result = new Changes();
                foreach (uint key in keys)
                {
                    string oldValue, newValue;
                    previous.TryGetValue(key, out oldValue);
                    current.Cache.TryGetValue(key, out newValue);
                    if (oldValue == newValue) continue;
                    result.before.Add(key, oldValue);
                    result.after.Add(key, newValue);
                }
                return result.before.Count == 0 ? null : result;
            }

            internal void Apply(EtcCache cache, bool forward)
            {
                if (cache == null) return;
                foreach (var pair in forward ? after : before)
                    cache.Update(pair.Key, pair.Value ?? "");
            }
        }

        [MethodImpl(256)]
        public bool CheckFast(uint num)
        {
            return Cache.ContainsKey(num);
        }
        [MethodImpl(256)]
        public string At(uint num, string def = "")
        {
            string str;
            if (Cache.TryGetValue(num, out str))
            {
                return str;
            }
            return def;
        }
        [MethodImpl(256)]
        public string S_At(uint num)
        {
            string str;
            if (Cache.TryGetValue(num, out str))
            {
                return " " + str;
            }
            return "";
        }
        [MethodImpl(256)]
        public bool TryGetValue(uint num, out string out_data)
        {
            return Cache.TryGetValue(num,out out_data);
        }

        public void Update(uint addr,string comment)
        {
            if (comment == "")
            {
                if (this.Cache.ContainsKey(addr))
                {
                    this.Cache.Remove(addr);
                }
            }
            else
            {
                this.Cache[addr] = comment;
            }
        }
        public void Remove(uint addr)
        {
            if (this.Cache.ContainsKey(addr))
            {
                this.Cache.Remove(addr);
            }
        }
        public void RemoveOverRange(uint addr)
        {
            uint[] keys = U.DicKeys(this.Cache);
            for (int i = 0; i < keys.Length; i++)
            {
                uint key = keys[i];
                if (key >= addr)
                {
                    this.Cache.Remove(key);
                }
            }
        }
        public void RemoveRange(uint addr, uint limit)
        {
            uint[] keys = U.DicKeys(this.Cache);
            for (int i = 0; i < keys.Length; i++)
            {
                uint key = keys[i];
                if (key >= addr && key < limit)
                {
                    this.Cache.Remove(key);
                }
            }
        }

        public void UpdateCode(uint startAddr,uint oldSize, List<EventScript.OneCode> codes)
        {
            uint addr = startAddr;
            for (int i = 0; i < codes.Count; i++)
            {
                EventScript.OneCode code = codes[i];
                string old;
                if (Cache.TryGetValue(addr, out old))
                {
                    if (old != code.Comment)
                    {
                        Cache[addr] = code.Comment;
                    }
                }
                else
                {
                    if (code.Comment != "")
                    {
                        Cache[addr] = code.Comment;
                    }
                }

                uint newAddr = addr + (uint)code.ByteData.Length;
                if (addr < newAddr)
                {
                    addr++;
                    for (; addr < newAddr; addr++)
                    {
                        if (Cache.TryGetValue(addr, out old))
                        {
                            if (old == "")
                            {
                                continue;
                            }
                            Cache.Remove(addr);
                        }
                    }
                }
            }

            uint endAddr = startAddr + oldSize;
            for( ; addr < endAddr ; addr ++)
            {
                if (Cache.ContainsKey(addr))
                {
                    Cache.Remove(addr);
                }
            }
        }

        public void RepointEtcData(uint oldAddr, uint oldSize, uint newAddr, bool keepSource = false)
        {
            var moved = new Dictionary<uint, string>();
            foreach (var pair in this.Cache)
            {
                if (pair.Key >= oldAddr && pair.Key < oldAddr + oldSize)
                    moved.Add(pair.Key, pair.Value);
            }
            if (!keepSource)
                foreach (uint key in moved.Keys) this.Cache.Remove(key);
            foreach (var pair in moved) this.Cache[newAddr + (pair.Key - oldAddr)] = pair.Value;
        }
        public void ShrinkEtcData(uint blank_start_addr, uint blank_size)
        {
            string fullfilename = U.ConfigEtcFilename(this.Type);
            Dictionary<uint, string> newDic = new Dictionary<uint, string>();
            foreach (var pair in this.Cache)
            {
                if (pair.Key >= blank_start_addr && pair.Key < blank_start_addr + blank_size)
                {//erase data
                }
                else
                {
                    newDic[pair.Key] = pair.Value;
                }
            }

            this.Cache = newDic;
        }
        public void SaveCurrent()
        {
            Save(Path.GetFileNameWithoutExtension(Program.ROM.Filename));
        }

        public void Save(string romBaseFilename)
        {
            if (this.Cache.Count >= 1)
            {
                U.SaveConfigEtcTSV1(this.Type, this.Cache, romBaseFilename);
            }
        }

        public void MakeAddressList(List<Address> list)
        {
            foreach (var pair in this.Cache)
            {
                Address.AddCommentData(list, pair.Key , pair.Value);
            }
        }
        void LoadSymbolNoDollGBASym(string symtxt)
        {
            string[] lines = File.ReadAllLines(symtxt);
            foreach (string line in lines)
            {
                //no$gba形式
                //800109C MMBDrawInventoryObjs
                string[] sp = line.Split((char[])null, StringSplitOptions.RemoveEmptyEntries);
                if (sp.Length < 2)
                {
                    continue;
                }
                string name = sp[1];
                uint addr = U.atoh(sp[0]);
                if (!U.isPointer(addr) || U.toOffset(addr) >= Program.ROM.Data.Length)
                {
                    continue;
                }

                if (name.Length <= 0)
                {
                    continue;
                }

                //型指定は無視
                if (name == ".thumb")
                {
                    continue;
                }
                else if (name == ".arm")
                {
                    continue;
                }
                else if (name.IndexOf(":") == 0)
                {
                    continue;
                }

                addr = DisassemblerTrumb.ProgramAddrToPlain(addr);
                addr = U.toOffset(addr);
                this.Cache[addr] = name;
            }
        }
    }
}
