using System.Collections;
using System.Collections.Generic;
using System.Reflection;

internal static class MorphCompressed
{
    private static readonly Dictionary<string, MemberInfo?> Cache = new();
    private const BindingFlags Flags = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;

    private static MemberInfo? Resolve(Type t, string name)
    {
        var key = t.FullName + "|" + name;
        if (Cache.TryGetValue(key, out var hit)) return hit;
        MemberInfo? found = t.GetField(name, Flags);
        if (found == null)
        {
            foreach (var p in t.GetProperties(Flags))
            {
                if (!string.Equals(p.Name, name, System.StringComparison.OrdinalIgnoreCase)) continue;
                if (p.GetIndexParameters().Length > 0) continue;
                found = p;
                break;
            }
        }
        Cache[key] = found;
        return found;
    }

    public static object? GetField(object? o, string name)
    {
        if (o == null) return null;
        try
        {
            var mi = Resolve(o.GetType(), name);
            if (mi is FieldInfo f) return f.GetValue(o);
            if (mi is PropertyInfo p) return p.GetValue(o);
        }
        catch { }
        return null;
    }

    private static int AsInt(object? o) => o switch
    {
        int i => i, uint u => (int)u, sbyte sb => sb, byte b => b,
        short s => s, ushort us => us, long l => (int)l,
        float f => (int)f, _ => 0
    };

    private static uint AsUInt(object? o) => o switch
    {
        uint u => u, int i => (uint)i, sbyte sb => (uint)sb, byte b => b,
        ushort us => us, short s => (uint)s, long l => (uint)l, _ => 0u
    };

    private static float AsFloat(object? o) => o switch
    {
        float f => f, double d => (float)d, int i => i, uint u => u, sbyte sb => sb, _ => 0f
    };

    private static bool AsBool(object? o) => o is bool b && b;

    private sealed class BitReader
    {
        private readonly uint[] _d;
        private int _bit;
        public BitReader(uint[] d) { _d = d; }
        public void Seek(long bitIndex) { _bit = (int)bitIndex; }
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
                v |= ((_d[idx] >> off) & mask) << got;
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

    public static List<Delta> DecodeLod(object? lodModel)
    {
        var res = new List<Delta>();
        try
        {
            var headers = GetField(lodModel, "PackedDeltaHeaders") as IEnumerable;
            var data = GetField(lodModel, "PackedDeltaData") as uint[];
            if (headers == null || data == null || data.Length == 0) return res;
            float posPrec = AsFloat(GetField(lodModel, "PositionPrecision"));
            float tanPrec = AsFloat(GetField(lodModel, "TangentPrecision"));
            var br = new BitReader(data);
            foreach (var h in headers)
            {
                if (h == null) continue;
                long off = AsUInt(GetField(h, "DataOffset"));
                long num = AsUInt(GetField(h, "NumElements"));
                bool bTan = AsBool(GetField(h, "bTangents"));
                int iBits = AsInt(GetField(h, "IndexBits"));
                var pb = GetField(h, "PositionBits");
                var tb = GetField(h, "TangentZBits");
                int pbx = AsInt(GetField(pb, "X")), pby = AsInt(GetField(pb, "Y")), pbz = AsInt(GetField(pb, "Z"));
                int tbx = AsInt(GetField(tb, "X")), tby = AsInt(GetField(tb, "Y")), tbz = AsInt(GetField(tb, "Z"));
                uint idxMin = AsUInt(GetField(h, "IndexMin"));
                var pm = GetField(h, "PositionMin");
                var tm = GetField(h, "TangentZMin");
                int pmx = AsInt(GetField(pm, "X")), pmy = AsInt(GetField(pm, "Y")), pmz = AsInt(GetField(pm, "Z"));
                int tmx = AsInt(GetField(tm, "X")), tmy = AsInt(GetField(tm, "Y")), tmz = AsInt(GetField(tm, "Z"));
                if (num > 2000000) num = 2000000;
                br.Seek(off * 8);
                for (long i = 0; i < num; i++)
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

    public static string Describe(object? morphObj)
    {
        try
        {
            var cm = GetCompressedModels(morphObj);
            var lods = GetField(morphObj, "MorphLODModels") as IEnumerable;
            int nlod = 0;
            if (lods != null) foreach (var unused in lods) nlod++;
            var first = cm != null && cm.Count > 0 ? cm[0] : null;
            var hdrs = first == null ? null : GetField(first, "PackedDeltaHeaders") as IEnumerable;
            int nh = 0;
            if (hdrs != null) foreach (var unused2 in hdrs) nh++;
            var data = first == null ? null : GetField(first, "PackedDeltaData") as uint[];
            return $"lods={nlod} compressed={(cm == null ? -1 : cm.Count)} hdrs={nh} words={(data == null ? -1 : data.Length)} posPrec={(first == null ? 0f : AsFloat(GetField(first, "PositionPrecision")))}";
        }
        catch (System.Exception ex) { return "err " + ex.GetType().Name; }
    }
}
