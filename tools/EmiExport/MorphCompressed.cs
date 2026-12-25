using System.Collections;
using System.Collections.Generic;
using System.Reflection;

internal static class MorphCompressed
{
    public static object? GetField(object? o, string name)
    {
        if (o == null) return null;
        var t = o.GetType();
        var flags = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
        var f = t.GetField(name, flags);
        if (f != null) { try { return f.GetValue(o); } catch { return null; } }
        foreach (var p in t.GetProperties(flags))
        {
            if (!string.Equals(p.Name, name, System.StringComparison.OrdinalIgnoreCase)) continue;
            if (p.GetIndexParameters().Length > 0) continue;
            try { return p.GetValue(o); } catch { return null; }
        }
        return null;
    }

    private static int ToI(object? o)
    {
        try { return o == null ? 0 : System.Convert.ToInt32(o); } catch { return 0; }
    }

    private static uint ToU(object? o)
    {
        try { return o == null ? 0u : System.Convert.ToUInt32(o); } catch { return 0u; }
    }

    private static float ToF(object? o)
    {
        try { return o == null ? 0f : System.Convert.ToSingle(o); } catch { return 0f; }
    }

    private static bool ToB(object? o)
    {
        try { return o != null && System.Convert.ToBoolean(o); } catch { return false; }
    }

    private sealed class BitReader
    {
        private readonly uint[] _d;
        private int _bit;
        public BitReader(uint[] d) { _d = d; }
        public void Seek(int bitIndex) { _bit = bitIndex; }
        public uint Read(int bits)
        {
            if (bits <= 0) return 0;
            uint v = 0; int got = 0;
            while (got < bits)
            {
                int idx = _bit >> 5;
                if (idx < 0 || idx >= _d.Length) return v;
                int off = _bit & 31;
                int take = System.Math.Min(bits - got, 32 - off);
                uint mask = take >= 32 ? uint.MaxValue : ((1u << take) - 1u);
                uint part = (_d[idx] >> off) & mask;
                v |= part << got;
                _bit += take; got += take;
            }
            return v;
        }
    }

    public sealed class Delta
    {
        public uint Index;
        public float PX, PY, PZ, TX, TY, TZ;
    }

    // 解码单个 LOD 的压缩 delta；失败返回空列表
    public static List<Delta> DecodeLod(object? lodModel)
    {
        var res = new List<Delta>();
        try
        {
            var headers = GetField(lodModel, "PackedDeltaHeaders") as IEnumerable;
            var data = GetField(lodModel, "PackedDeltaData") as uint[];
            if (headers == null || data == null || data.Length == 0) return res;
            float posPrec = ToF(GetField(lodModel, "PositionPrecision"));
            float tanPrec = ToF(GetField(lodModel, "TangentPrecision"));
            var br = new BitReader(data);
            foreach (var h in headers)
            {
                if (h == null) continue;
                uint off = ToU(GetField(h, "DataOffset"));
                uint num = ToU(GetField(h, "NumElements"));
                bool bTan = ToB(GetField(h, "bTangents"));
                int iBits = ToI(GetField(h, "IndexBits"));
                var pb = GetField(h, "PositionBits");
                var tb = GetField(h, "TangentZBits");
                int pbx = ToI(GetField(pb, "X")), pby = ToI(GetField(pb, "Y")), pbz = ToI(GetField(pb, "Z"));
                int tbx = ToI(GetField(tb, "X")), tby = ToI(GetField(tb, "Y")), tbz = ToI(GetField(tb, "Z"));
                uint idxMin = ToU(GetField(h, "IndexMin"));
                var pm = GetField(h, "PositionMin");
                var tm = GetField(h, "TangentZMin");
                int pmx = ToI(GetField(pm, "X")), pmy = ToI(GetField(pm, "Y")), pmz = ToI(GetField(pm, "Z"));
                int tmx = ToI(GetField(tm, "X")), tmy = ToI(GetField(tm, "Y")), tmz = ToI(GetField(tm, "Z"));
                if (num > 2000000) num = 2000000;
                br.Seek((int)off * 8);
                for (uint i = 0; i < num; i++)
                {
                    var d = new Delta();
                    d.Index = br.Read(iBits) + idxMin;
                    d.PX = (br.Read(pbx) + pmx) * posPrec;
                    d.PY = (br.Read(pby) + pmy) * posPrec;
                    d.PZ = (br.Read(pbz) + pmz) * posPrec;
                    if (bTan)
                    {
                        d.TX = (br.Read(tbx) + tmx) * tanPrec;
                        d.TY = (br.Read(tby) + tmy) * tanPrec;
                        d.TZ = (br.Read(tbz) + tmz) * tanPrec;
                    }
                    res.Add(d);
                }
            }
        }
        catch { }
        return res;
    }

    public static List<object?>? GetCompressedModels(object? morphObj)
    {
        var arr = GetField(morphObj, "_compressedLODModels") as IEnumerable;
        if (arr == null) return null;
        var list = new List<object?>();
        foreach (var x in arr) list.Add(x);
        return list;
    }
}
