using System.Diagnostics;
using System.Text;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Assets.Exports.Animation;
using CUE4Parse.UE4.Assets.Exports.SkeletalMesh;
using CUE4Parse.UE4.Versions;
using CUE4Parse_Conversion;
using CUE4Parse_Conversion.Options;

internal static class Program
{
    private static string PakDir = "";
    private static string UsmapPath = "";

    private static DefaultFileProvider Make(EGame game, bool withUsmap)
    {
        var p = new DefaultFileProvider(PakDir, SearchOption.TopDirectoryOnly, true, new VersionContainer(game));
        if (withUsmap && File.Exists(UsmapPath))
            p.MappingsContainer = new FileUsmapTypeMappingsProvider(UsmapPath);
        p.Initialize();
        if (withUsmap) ApplyStructFix(p);
        foreach (var mname in new[] { "Mount", "MountVfs" })
        {
            var mi = p.GetType().GetMethod(mname, Type.EmptyTypes);
            if (mi == null) continue;
            try { mi.Invoke(p, null); } catch { }
        }
        return p;
    }

    private static bool StructFixOn => Environment.GetEnvironmentVariable("EMI_STRUCTFIX") == "1";
    private static bool _fixLogged;

    private static void ApplyStructFix(DefaultFileProvider dp)
    {
        try
        {
            var mc = dp.MappingsContainer;
            if (mc == null) { Console.WriteLine("[fix] container=null"); return; }
            var tm = mc.MappingsForGame;
            if (tm == null) { Console.WriteLine("[fix] MappingsForGame=null"); return; }
            var types = tm.Types;
            if (!_fixLogged)
            {
                _fixLogged = true;
                Console.WriteLine($"[fix] types={types.Count} structfix={StructFixOn}");
                foreach (var key in new[] { "StaticMesh", "SkeletalMesh" })
                {
                    if (!types.TryGetValue(key, out var st)) { Console.WriteLine($"[fix] type {key} MISSING"); continue; }
                    var props = st.Properties;
                    Console.WriteLine($"[fix] {key} propCount={st.PropertyCount} mapped={(props == null ? -1 : props.Count)}");
                    if (props == null) continue;
                    foreach (var kv in props.OrderBy(k => k.Key))
                    {
                        var mt = kv.Value.MappingType;
                        Console.WriteLine($"[fix] {key}#{kv.Key} {kv.Value.Name} t={mt.Type} st={mt.StructType} in={mt.InnerType?.Type} ins={mt.InnerType?.StructType} arr={kv.Value.ArraySize}");
                    }
                }
            }
            if (!StructFixOn) return;
            InjectStruct(tm, "FMeshUVChannelInfo", new (string, string, string, int)[] {
                ("bInitialized", "BoolProperty", "", 0),
                ("bOverrideDensities", "BoolProperty", "", 0),
                ("LocalUVDensities", "FloatProperty", "", 4) });
            InjectStruct(tm, "FStaticMaterial", new (string, string, string, int)[] {
                ("MaterialInterface", "ObjectProperty", "", 0),
                ("MaterialSlotName", "NameProperty", "", 0),
                ("ImportedMaterialSlotName", "NameProperty", "", 0),
                ("UVChannelData", "StructProperty", "FMeshUVChannelInfo", 0) });
        }
        catch (Exception e) { Console.WriteLine("[fix-err] " + e.GetType().FullName + ": " + e.Message); }
    }

    private static void InjectStruct(CUE4Parse.MappingsProvider.TypeMappings tm, string name, (string n, string t, string st, int arr)[] props)
    {
        try
        {
            var types = tm.Types;
            if (types.ContainsKey(name)) { Console.WriteLine($"[fix] exists {name} (skip)"); return; }
            var d = new Dictionary<int, CUE4Parse.MappingsProvider.PropertyInfo>();
            for (var i = 0; i < props.Length; i++)
            {
                var pt = new CUE4Parse.MappingsProvider.PropertyType(props[i].t, string.IsNullOrEmpty(props[i].st) ? null : props[i].st);
                d[i] = new CUE4Parse.MappingsProvider.PropertyInfo(i, props[i].n, pt, props[i].arr > 1 ? props[i].arr : (int?) null);
            }
            types[name] = new CUE4Parse.MappingsProvider.Struct(tm, name, null, d, props.Length);
            Console.WriteLine($"[fix] injected {name} n={props.Length}");
        }
        catch (Exception e) { Console.WriteLine($"[fix-inject-err] {name} {e.GetType().Name}: {e.Message}"); }
    }

    private static void DumpResults(IReadOnlyList<ExportResult> results, string label)
    {
        var ok = results.Count(r => r.Success);
        var fail = results.Count - ok;
        Console.WriteLine($"[{label}] total={results.Count} ok={ok} fail={fail}");
        foreach (var r in results.Where(r => r.Success).Take(5))
            Console.WriteLine($"  [ok] {r.ObjectPath} -> {string.Join(",", r.DiskFilePaths ?? new List<string>())}");
        foreach (var r in results.Where(r => !r.Success).Take(3))
        {
            Console.WriteLine($"  [fail] {r.ObjectPath} :: {r.Error?.GetType().Name}: {r.Error?.Message}");
            var st = r.Error?.StackTrace ?? "";
            foreach (var line in st.Split('\n').Take(12)) Console.WriteLine("      " + line.Trim());
        }
    }

    // ---------- mesh diagnostics helpers (reflection only, no hard type deps) ----------
    private static void DumpProps(object o, string label, string skipName)
    {
        if (o == null) { Console.WriteLine($"[d] {label}=null"); return; }
        foreach (var p in o.GetType().GetProperties(System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance))
        {
            if (p.GetIndexParameters().Length > 0 || p.Name == skipName) continue;
            string val;
            try
            {
                var v = p.GetValue(o);
                if (v == null) val = "null";
                else if (v is System.Array arr) val = v.GetType().Name + "[" + arr.Length + "]";
                else if (v is string str) val = "\"" + str + "\"";
                else val = v.GetType().Name + "=" + v;
            }
            catch (Exception e) { val = "throw " + e.GetType().Name; }
            Console.WriteLine($"[d] {label}.{p.Name}={val}");
        }
    }

    private static object GetMember(object o, string name)
    {
        if (o == null) return null;
        var t = o.GetType();
        var pi = t.GetProperty(name);
        if (pi != null) { try { return pi.GetValue(o); } catch { return null; } }
        var fi = t.GetField(name);
        if (fi != null) { try { return fi.GetValue(o); } catch { return null; } }
        return null;
    }

    private static string PropBrief(object o, string name)
    {
        if (o == null) return "<obj-null>";
        var t = o.GetType();
        if (t.GetProperty(name) == null && t.GetField(name) == null) return "<no-member>";
        try
        {
            var v = GetMember(o, name);
            if (v == null) return "null";
            if (v is System.Array arr) return v.GetType().Name + "[" + arr.Length + "]";
            return v.GetType().Name + "=" + v;
        }
        catch (Exception e) { return "throw " + e.GetType().Name + ":" + e.Message; }
    }

    private static void DumpTags(object obj, string label)
    {
        var tags = GetMember(obj, "Properties") as System.Collections.IEnumerable;
        if (tags == null) { Console.WriteLine($"[tags] {label}=null"); return; }
        var n = 0;
        foreach (var t in tags)
        {
            n++;
            if (n > 60) break;
            Console.WriteLine($"[tags] {label}#{n} name={PropBrief(t, "Name")} type={PropBrief(t, "Type")} size={PropBrief(t, "Size")}");
        }
        Console.WriteLine($"[tags] {label} shown={n}");
    }

    private static void DumpUsmap(DefaultFileProvider dp)
    {
        var mc = GetMember(dp, "MappingsContainer");
        if (mc == null) { Console.WriteLine("[usmap] container=null"); return; }
        Console.WriteLine("[usmap] container=" + mc.GetType().FullName);
        var types = GetMember(mc, "Types");
        if (types is not System.Collections.IDictionary dict)
        {
            Console.WriteLine("[usmap] Types not dictionary: " + (types == null ? "null" : types.GetType().Name));
            return;
        }
        Console.WriteLine("[usmap] types=" + dict.Count);
        foreach (var key in new[] { "SkeletalMesh", "Skeleton", "StaticMesh" })
        {
            if (!dict.Contains(key)) { Console.WriteLine($"[usmap] type {key} missing"); continue; }
            var st = dict[key];
            var ps = GetMember(st, "Properties");
            if (ps is System.Collections.IEnumerable pe)
            {
                var names = new List<string>();
                foreach (var p in pe) names.Add(Convert.ToString(GetMember(p, "Name")));
                Console.WriteLine($"[usmap] {key} props({names.Count})={string.Join(",", names)}");
            }
            else Console.WriteLine($"[usmap] {key} props=<none> struct={st?.GetType().Name}");
        }
    }

    private static void DiagMesh(USkeletalMesh m, string outRoot)
    {
        Console.WriteLine($"[diag] ==== mesh={m.Name} cls={m.GetType().FullName}");
        DumpProps(m, "mesh", "LODModels");
        DumpTags(m, "mesh");
        var lodsProp = m.GetType().GetProperty("LODModels");
        object lodsObj = null;
        try { lodsObj = lodsProp?.GetValue(m); } catch (Exception e) { Console.WriteLine("[diag] LODModels throw " + e.GetType().Name); }
        if (lodsObj is not System.Collections.IEnumerable lods) { Console.WriteLine("[diag] LODModels=null/not-enumerable"); return; }

        var i = 0;
        foreach (var lodObj in lods)
        {
            if (lodObj == null) { Console.WriteLine($"[diag] lod{i}=null"); i++; continue; }
            Console.WriteLine($"[diag] lod{i} cls={lodObj.GetType().FullName}");
            foreach (var pn in new[] { "Indices", "VertexBufferGPUSkin", "Sections", "Chunks", "NumTexCoords", "NumVertices", "SkipLod", "RequiredBones", "ActiveBoneIndices" })
                Console.WriteLine($"[diag]   lod{i}.{pn} -> {PropBrief(lodObj, pn)}");

            var vb = (lodObj.GetType().GetProperty("VertexBufferGPUSkin"))?.GetValue(lodObj);
            if (vb != null)
            {
                foreach (var qn in new[] { "bUseFullPrecisionUVs", "bUsePackedPosition", "VertsFloat", "VertsHalf" })
                    Console.WriteLine($"[diag]     vb.{qn} -> {PropBrief(vb, qn)}");
                var gm = vb.GetType().GetMethod("GetVertexCount", Type.EmptyTypes);
                if (gm != null)
                {
                    try { Console.WriteLine($"[diag]     vb.GetVertexCount()={gm.Invoke(vb, null)}"); }
                    catch (Exception e) { Console.WriteLine($"[diag]     vb.GetVertexCount() throw {e.GetType().Name}"); }
                }
            }

            var secs = (lodObj.GetType().GetProperty("Sections"))?.GetValue(lodObj) as System.Array;
            if (secs != null && secs.Length > 0)
            {
                var s0 = secs.GetValue(0);
                foreach (var qn in new[] { "NumVertices", "BaseVertexIndex", "MaterialIndex", "FirstIndex", "NumTriangles", "SoftVertices", "BoneMap" })
                    Console.WriteLine($"[diag]     sec0.{qn} -> {PropBrief(s0, qn)}");
                var sv = (s0?.GetType().GetProperty("SoftVertices"))?.GetValue(s0) as System.Array;
                if (sv != null && sv.Length > 0)
                {
                    var v0 = sv.GetValue(0);
                    foreach (var qn in new[] { "Position", "Color" })
                        Console.WriteLine($"[diag]       soft0.{qn} -> {PropBrief(v0, qn)}");
                }
            }
            i++;
            if (i >= 2) break;
        }

        try
        {
            var sess = new ExportSession { MaxDegreeOfParallelism = 1 };
            sess.Add(m);
            var dir = Path.Combine(outRoot, "meshdiag");
            Directory.CreateDirectory(dir);
            var rr = sess.RunAsync(dir, new ExportOptions(meshFormat: EMeshFormat.ActorX, exportMaterials: false)).GetAwaiter().GetResult();
            foreach (var r in rr)
            {
                Console.WriteLine($"[diag-exp] ok={r.Success} files={string.Join(",", r.DiskFilePaths ?? new List<string>())}");
                if (r.Error != null)
                {
                    Console.WriteLine("[diag-exp] " + r.Error.GetType().FullName + ": " + r.Error.Message);
                    var st = r.Error.StackTrace ?? "";
                    foreach (var line in st.Split('\n').Take(20)) Console.WriteLine("[diag-exp-stack] " + line.Trim());
                    var inner = r.Error.InnerException;
                    while (inner != null)
                    {
                        Console.WriteLine("[diag-exp-inner] " + inner.GetType().FullName + ": " + inner.Message);
                        inner = inner.InnerException;
                    }
                }
            }
        }
        catch (Exception e)
        {
            Console.WriteLine("[diag-exp-ex] " + e.GetType().FullName + ": " + e.Message);
            var st = e.StackTrace ?? "";
            foreach (var line in st.Split('\n').Take(20)) Console.WriteLine("[diag-exp-ex-stack] " + line.Trim());
        }
    }

    private static async Task<int> Main(string[] args)
    {
        PakDir = Path.GetFullPath(args[0]);
        UsmapPath = Path.GetFullPath(args[1]);
        var outDir = Path.GetFullPath(args[2]);
        var mode = args.Length > 3 ? args[3].Trim().ToLowerInvariant() : "all";
        var limit = args.Length > 4 ? int.Parse(args[4]) : 0;
        var filter = args.Length > 5 ? args[5].Trim() : "";
        var forcedGame = args.Length > 6 ? args[6].Trim() : "";
        Directory.CreateDirectory(outDir);
        var sw = Stopwatch.StartNew();
        Console.WriteLine($"[cfg] pakDir={PakDir} mode={mode} limit={limit} filter={filter} forcedGame={forcedGame}");

        var games = Enum.GetValues<EGame>().Where(g => g.ToString().Contains("UE5")).ToList();
        var game = EGame.GAME_UE5_EA_Legacy;
        var useUsmap = true;

        if (mode == "gameprobe")
        {
            var probeP = Make(EGame.GAME_UE5_EA_Legacy, true);
            var samples = probeP.Files.Keys.Where(k => k.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase)
                                                       && k.IndexOf("/Engine/", StringComparison.OrdinalIgnoreCase) < 0)
                                            .Take(12).ToList();
            probeP.Dispose();
            var order = new List<EGame>();
            foreach (var name in new[] { "GAME_UE5_9", "GAME_UE5_8", "GAME_UE5_7", "GAME_UE5_6", "GAME_UE5_5", "GAME_UE5_4", "GAME_UE5_3", "GAME_UE5_2", "GAME_UE5_1", "GAME_UE5_0", "GAME_UE5_EA", "GAME_UE5_EA_Legacy" })
                if (Enum.TryParse<EGame>(name, true, out var g) && !order.Contains(g)) order.Add(g);
            foreach (var g in games) if (!order.Contains(g)) order.Add(g);
            var bestOk = -1;
            foreach (var g in order)
            {
                var ok = 0;
                try
                {
                    var p = Make(g, true);
                    foreach (var s in samples) { try { p.LoadPackage(s).GetExports().ToList(); ok++; } catch { } }
                    p.Dispose();
                }
                catch { }
                Console.WriteLine($"[probe] {g} ok={ok}/{samples.Count}");
                if (ok > bestOk) { bestOk = ok; game = g; }
            }
            Console.WriteLine($"[winner] {game} ok={bestOk}");
            mode = "all";
        }

        if (mode == "meshdiag")
        {
            var tryGames = new List<EGame> { EGame.GAME_UE5_EA_Legacy, EGame.GAME_UE5_0, EGame.GAME_UE5_EA };
            if (!string.IsNullOrEmpty(forcedGame) && Enum.TryParse<EGame>(forcedGame, true, out var fg2) && !tryGames.Contains(fg2))
                tryGames.Insert(0, fg2);
            foreach (var g in tryGames)
            {
                Console.WriteLine($"[diag] ############ game={g} ############");
                DefaultFileProvider dp = null;
                try { dp = Make(g, true); }
                catch (Exception e) { Console.WriteLine($"[diag] init-fail {e.GetType().Name}: {e.Message}"); continue; }

                var cand = dp.Files.Keys.Where(k => k.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase)
                                                     && k.IndexOf("/Engine/", StringComparison.OrdinalIgnoreCase) < 0
                                                     && (string.IsNullOrEmpty(filter) || k.IndexOf(filter, StringComparison.OrdinalIgnoreCase) >= 0))
                                        .ToList();
                Console.WriteLine($"[diag] game={g} candidate-uassets={cand.Count}");
                DumpUsmap(dp);
                var found = 0;
                var scanned = 0;
                foreach (var k in cand)
                {
                    scanned++;
                    USkeletalMesh sm = null;
                    List<UObject> exps = null;
                    try { exps = dp.LoadPackage(k).GetExports().ToList(); sm = exps.OfType<USkeletalMesh>().FirstOrDefault(); }
                    catch (Exception e) { if (loadLog++ < 3) Console.WriteLine($"[diag] load-fail {k} {e.GetType().Name}: {e.Message}"); continue; }
                    if (sm == null) continue;
                    found++;
                    Console.WriteLine($"[diag] hit {k}");
                    foreach (var ex in exps)
                    {
                        if (ex == null || ex.ExportType != "Skeleton") continue;
                        Console.WriteLine($"[diag] sibling-skeleton={ex.Name}");
                        DumpTags(ex, "skeleton");
                    }
                    DiagMesh(sm, outDir);
                    if (found >= 3) break;
                    if (scanned > 400) break;
                }
                Console.WriteLine($"[diag] game={g} meshes-found={found} scanned={scanned}");
                dp.Dispose();
                if (found > 0) break;
            }
            Console.WriteLine($"[done] mode=meshdiag elapsed={sw.Elapsed.TotalMinutes:F1}min");
            return 0;
        }

        // allow "GAME_UE5_1|nousmap" / "GAME_UE5_1|usmap" modifiers
        var probeNoUsmap = false;
        if (forcedGame.Contains('|'))
        {
            var parts = forcedGame.Split('|');
            forcedGame = parts[0].Trim();
            foreach (var mod in parts.Skip(1))
                if (mod.Trim().Equals("nousmap", StringComparison.OrdinalIgnoreCase)) probeNoUsmap = true;
        }
        if (probeNoUsmap) useUsmap = false;

        if (mode == "umap")
        {
            var mp = new CUE4Parse.MappingsProvider.Usmap.FileUsmapTypeMappingsProvider(UsmapPath);
            object dictObj = null;
            foreach (var p in mp.GetType().GetProperties(System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance))
            {
                if (typeof(System.Collections.IDictionary).IsAssignableFrom(p.PropertyType) || p.PropertyType.Name.StartsWith("IReadOnlyDictionary"))
                { try { dictObj = p.GetValue(mp); Console.WriteLine("[umap] dict-prop=" + p.Name); } catch { } }
                if (dictObj is System.Collections.IDictionary) break;
            }
            var dict = dictObj as System.Collections.IDictionary;
            Console.WriteLine("[umap] provider=" + mp.GetType().FullName + " count=" + (dict == null ? -1 : dict.Count));
            if (dict != null)
            {
                var keys = dict.Keys.Cast<object>().Select(o => o.ToString()).OrderBy(x => x).ToList();
                File.WriteAllLines(Path.Combine(outDir, "usmap_structs.txt"), keys);
                Console.WriteLine("[umap] sample=" + string.Join(",", keys.Take(30)));
                foreach (var q in new[] { "FStaticMaterial", "FStaticMeshRenderData", "FStaticMeshLODResources", "FMorphTargetLODModel", "FMorphTargetDelta", "FStaticMeshVertexBuffers", "FPositionVertexBuffer", "FStaticMeshSection", "FStaticMeshComponentLODInfo" })
                    Console.WriteLine($"[umap] has({q})={keys.Contains(q)}");
                foreach (var n in keys.Where(k => k.IndexOf("StaticMesh", StringComparison.OrdinalIgnoreCase) >= 0 || k.IndexOf("Morph", StringComparison.OrdinalIgnoreCase) >= 0))
                    Console.WriteLine("[umap] hit " + n);
            }
            Console.WriteLine("[done] mode=umap");
            return 0;
        }

        if (!string.IsNullOrEmpty(forcedGame) && Enum.TryParse<EGame>(forcedGame, true, out var fg)) game = fg;
        Console.WriteLine($"[game] {game} usmap={useUsmap}");

        var provider = Make(game, useUsmap);
        if (mode == "rawdump")
        {
            var rawDir = Path.Combine(outDir, "raw");
            Directory.CreateDirectory(rawDir);
            var wants = filter.Split(';', StringSplitOptions.RemoveEmptyEntries).Select(x => x.Trim()).Where(x => x.Length > 0).ToList();
            Console.WriteLine("[raw] wants=" + wants.Count + " pakDir=" + PakDir);
            var methods = provider.GetType().GetMethods(System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance)
                                   .Where(m => m.Name == "SavePackage").ToList();
            foreach (var m in methods)
                Console.WriteLine("[raw-api] " + m.Name + "(" + string.Join(", ", m.GetParameters().Select(x => x.ParameterType.Name + " " + x.Name)) + ")");
            foreach (var w in wants)
            {
                var key = provider.Files.Keys.FirstOrDefault(k => k.EndsWith("/" + w + ".uasset", StringComparison.OrdinalIgnoreCase))
                          ?? provider.Files.Keys.FirstOrDefault(k => k.Equals(w + ".uasset", StringComparison.OrdinalIgnoreCase))
                          ?? provider.Files.Keys.FirstOrDefault(k => k.EndsWith("/" + w, StringComparison.OrdinalIgnoreCase));
                if (key == null) { Console.WriteLine("[raw-miss] " + w); continue; }
                Console.WriteLine("[raw-hit] " + key);
                var baseName = Path.GetFileName(key);
                var rawDone = false;
                try
                {
                    var mSave = provider.GetType().GetMethods()
                        .FirstOrDefault(x => x.Name == "SavePackage" && x.GetParameters().Length == 1 && x.GetParameters()[0].ParameterType == typeof(string));
                    if (mSave == null) throw new Exception("no SavePackage(string)");
                    var ret = mSave.Invoke(provider, new object[] { key });
                    if (ret is System.Collections.IEnumerable en)
                    {
                        foreach (var kv in en)
                        {
                            var t = kv!.GetType();
                            var kk = t.GetProperty("Key")!.GetValue(kv) as string ?? "data";
                            var vv = t.GetProperty("Value")!.GetValue(kv) as byte[];
                            if (vv == null || vv.Length == 0) continue;
                            var f = Path.Combine(rawDir, kk.Replace('/', '_').Replace('\\', '_'));
                            File.WriteAllBytes(f, vv);
                            Console.WriteLine("[raw-out] " + f + " " + vv.Length);
                            rawDone = true;
                        }
                    }
                }
                catch (Exception ex) { Console.WriteLine("[raw-err] " + ex.GetType().Name + ": " + (ex.InnerException ?? ex).Message); }
                if (!rawDone) Console.WriteLine("[raw-fail] " + key);
            }
            Console.WriteLine("[done] mode=rawdump");
            return 0;
        }

        var assetKeys = provider.Files.Keys.Where(k => k.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase)
                                                       && k.IndexOf("/Engine/", StringComparison.OrdinalIgnoreCase) < 0).ToList();
        Console.WriteLine($"[files] uasset={assetKeys.Count}");
        foreach (var mk in provider.Files.Keys.Where(k => k.IndexOf("usmap", StringComparison.OrdinalIgnoreCase) >= 0 || k.IndexOf("Mappings", StringComparison.OrdinalIgnoreCase) >= 0).Take(20))
            Console.WriteLine("[mapfile] " + mk);

        var anims = new List<UObject>();
        var meshes = new List<UObject>();
        var skeletons = new List<UObject>();
        var statics = new List<UObject>();
        var sounds = new List<UObject>();
        var morphs = new List<UObject>();
        var typeCounts = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        var loadErrs = 0;
        var done = 0;
        var staticAddrs = new List<string>();
        var keysFile = Environment.GetEnvironmentVariable("EMI_STATIC_KEYS_FILE");
        var keysDump = Environment.GetEnvironmentVariable("EMI_STATIC_KEYS_DUMP");
        var keysList = new List<string>();
        if (!string.IsNullOrEmpty(keysFile) && File.Exists(keysFile))
            keysList = File.ReadAllLines(keysFile).Where(x => x.Trim().Length > 0).ToList();
        if (keysList.Count > 0) { assetKeys = new List<string>(); Console.WriteLine($"[keys-mode] all={keysList.Count}"); }
        var streamMode = Environment.GetEnvironmentVariable("EMI_STREAM") == "1";
        var streamChunk = int.TryParse(Environment.GetEnvironmentVariable("EMI_CHUNK"), out var _sc) && _sc > 0 ? _sc : 50;
        var streamOff = int.TryParse(Environment.GetEnvironmentVariable("EMI_OFFSET"), out var _so) ? Math.Max(0, _so) : 0;
        var streamDop = (int.TryParse(Environment.GetEnvironmentVariable("EMI_DOP"), out var _sd) && _sd > 0) ? _sd : 2;
        var batch = new List<UObject>();
        var staticSeen = 0;
        var streamExported = 0;
        foreach (var k in assetKeys)
        {
            done++;
            if (!string.IsNullOrEmpty(filter) && k.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0) continue;
            try
            {
                var _exps = provider.LoadPackage(k).GetExports().ToArray();
                for (int _ei = 0; _ei < _exps.Length; _ei++)
                {
                    var ex = _exps[_ei];
                    var t = ex.ExportType ?? ex.GetType().Name;
                    typeCounts[t] = typeCounts.GetValueOrDefault(t) + 1;
                    if (ex is UAnimationAsset) anims.Add(ex);
                    else if (ex is USkeletalMesh) meshes.Add(ex);
                    else if (ex is USkeleton) skeletons.Add(ex);
                    else if (ex is CUE4Parse.UE4.Assets.Exports.StaticMesh.UStaticMesh)
                    {
                        staticAddrs.Add(k + "\t" + _ei);
                        if (streamMode)
                        {
                            if (staticSeen >= streamOff) batch.Add(ex);
                            staticSeen++;
                            if (batch.Count >= streamChunk)
                            {
                                Extra.ExportMeshes(batch, Path.Combine(outDir, "static"), "static", 0, streamDop);
                                streamExported += batch.Count;
                                Console.WriteLine($"[stream] flushed seen={staticSeen} exported={streamExported}");
                                batch.Clear();
                                GC.Collect();
                                GC.WaitForPendingFinalizers();
                            }
                        }
                        else statics.Add(ex);
                    }
                    else if (t == "SoundWave") sounds.Add(ex);
                    else if (t == "MorphTarget") morphs.Add(ex);
                }
            }
            catch (Exception e)
            {
                loadErrs++;
                if (loadErrs <= 5) Console.WriteLine("[loaderr] " + k + " " + e.GetType().Name + ": " + e.Message);
            }
            if (done % 500 == 0)
                Console.WriteLine($"[progress] {done}/{assetKeys.Count} anims={anims.Count} meshes={meshes.Count} skels={skeletons.Count} errs={loadErrs} {sw.Elapsed.TotalSeconds:F0}s");
        // EMI: limit no longer truncates collection; it only caps the export stage

        }
        if (streamMode)
        {
            if (batch.Count > 0)
            {
                Extra.ExportMeshes(batch, Path.Combine(outDir, "static"), "static", 0, streamDop);
                streamExported += batch.Count;
                batch.Clear();
            }
            Console.WriteLine($"[stream] done seen={staticSeen} exported={streamExported} off={streamOff} chunk={streamChunk}");
            return 0;
        }
        Console.WriteLine($"[collect] anims={anims.Count} meshes={meshes.Count} skels={skeletons.Count} loadErrs={loadErrs}");
        if (!string.IsNullOrEmpty(keysDump))
        {
            await File.WriteAllLinesAsync(keysDump, staticAddrs);
            Console.WriteLine($"[static-keys] wrote={staticAddrs.Count} -> {keysDump}");
            return 0;
        }
        var top = new StringBuilder();
        foreach (var kv in typeCounts.OrderByDescending(x => x.Value).Take(40)) top.AppendLine($"{kv.Value}\t{kv.Key}");
        Console.WriteLine("[types]\n" + top);
        await File.WriteAllTextAsync(Path.Combine(outDir, "types.txt"), top.ToString());

        var wantMesh = mode is "mesh" or "all";
        var wantAnim = mode is "anim" or "all";
        if (keysList.Count > 0)
        {
            var _chunk = int.TryParse(Environment.GetEnvironmentVariable("EMI_CHUNK"), out var _ck) && _ck > 0 ? _ck : 40;
            var _ko = int.TryParse(Environment.GetEnvironmentVariable("EMI_KEY_OFFSET"), out var _koV) ? Math.Max(0, _koV) : 0;
            var _slice = keysList.Skip(_ko).Take(_chunk).ToList();
            foreach (var _line in _slice)
            {
                var _pp = _line.Split('\t');
                if (_pp.Length < 2) continue;
                try
                {
                    var _e = provider.LoadPackage(_pp[0]).GetExports().ToArray();
                    var _ix = int.Parse(_pp[1]);
                    if (_ix < _e.Length && _e[_ix] is CUE4Parse.UE4.Assets.Exports.StaticMesh.UStaticMesh _m) statics.Add(_m);
                }
                catch (Exception _ex) { loadErrs++; if (loadErrs <= 5) Console.WriteLine("[keyserr] " + _pp[0] + " " + _ex.GetType().Name + ": " + _ex.Message); }
            }
            Console.WriteLine($"[keys-slice] chunk={_chunk} off={_ko} got={statics.Count} of all={keysList.Count}");
        }
        var wantExtra = mode is "extra";
        var wantStatic = wantExtra || mode == "static" || mode == "staticall";
        var wantSound = wantExtra || mode == "sound" || mode == "soundall";
        var wantMorph = wantExtra || mode == "morph" || mode == "morphall";
        Console.WriteLine($"[counts] static={statics.Count} sound={sounds.Count} morph={morphs.Count}");
        if (mode == "probe")
        {
            try
            {
                Console.WriteLine("[probe] branch entered statics=" + statics.Count);
                var probeLog = Path.Combine(outDir, "probe.txt");
                ProbeX.Dump(statics, "static", 2, probeLog);
                ProbeX.Dump(sounds, "sound", 3, probeLog);
                ProbeX.Dump(morphs, "morph", 2, probeLog);
                ProbeX.Dump(meshes, "skm", 1, probeLog);
                Console.WriteLine("[probe] done file=" + probeLog + " exists=" + File.Exists(probeLog));
            }
            catch (Exception ex) { Console.WriteLine("[probe-err] " + ex); }
            foreach (var sm in statics.Take(6))
            {
                try
                {
                    var rd = Extra.Member(sm, "RenderData");
                    var lods = Extra.Member(rd, "LODs") as Array;
                    var nan = Extra.Member(rd, "NaniteResources");
                    var cooked = Extra.Member(sm, "bCooked");
                    var mats = Extra.Member(sm, "StaticMaterials") as System.Collections.ICollection;
                    Console.WriteLine($"[sm] {sm.Name} renderData={(rd == null ? "null" : "ok")} lods={(lods == null ? -1 : lods.Length)} nanite={(nan != null)} bCooked={cooked} staticMats={(mats == null ? -1 : mats.Count)}");
                    if (sm == statics[0]) { DumpTags(sm, "sm"); Console.WriteLine("[sm] props: " + string.Join(",", sm.GetType().GetProperties().Where(x => x.GetIndexParameters().Length == 0).Select(x => { try { var v = x.GetValue(sm); return x.Name + "=" + (v == null ? "null" : (v is System.Array a ? a.Length.ToString() : v.ToString())); } catch { return x.Name + "=ERR"; } }))); }
                }
                catch (Exception ex) { Console.WriteLine($"[sm] {sm.Name} ERR {ex.GetType().Name}"); }
            }
            foreach (var swObj in sounds.Take(3))
            {
                try
                {
                    var cfd = Extra.Member(swObj, "CompressedFormatData");
                    var fmts = Extra.Member(cfd, "Formats") as System.Collections.ICollection;
                    var raw = Extra.Member(swObj, "RawData");
                    var rdc = Extra.Member(swObj, "RenderData");
                    var rpd = Extra.Member(swObj, "RunningPlatformData");
                    var chs = rpd == null ? null : Extra.Member(rpd, "Chunks") as System.Collections.ICollection;
                    long cbytes = 0; int cn = 0;
                    if (chs != null) foreach (var c in chs) { cn++; var bd = Extra.Member(c, "BulkData"); var dd = Extra.Member(bd, "Data") as byte[]; if (dd != null) cbytes += dd.Length; }
                    var stream = Extra.Member(swObj, "bStreaming");
                    Console.WriteLine($"[sw] {swObj.Name} fmt={(fmts == null ? "null" : fmts.Count.ToString())} raw={(raw == null ? (rdc == null ? "null" : "render") : "ok")} streaming={stream} chunks={cn} chunkBytes={cbytes}");
                }
                catch (Exception ex) { Console.WriteLine($"[sw] {swObj.Name} ERR {ex.GetType().Name}"); }
            }
        }
        var emiOffset = int.TryParse(Environment.GetEnvironmentVariable("EMI_OFFSET"), out var _emiOff) ? Math.Max(0, _emiOff) : 0;
        if (keysList.Count > 0) emiOffset = 0;
        var emiDop = (int.TryParse(Environment.GetEnvironmentVariable("EMI_DOP"), out var _emiDop) && _emiDop > 0) ? _emiDop : 4;
        Console.WriteLine($"[cfg] emiOffset={emiOffset} emiDop={emiDop}");
        if (emiOffset > 0 && wantStatic && statics.Count > 0)
        {
            var all = statics.Count;
            statics = statics.Skip(emiOffset).ToList();
            Console.WriteLine($"[slice] static all={all} offset={emiOffset} remaining={statics.Count}");
        }
        if (wantStatic && statics.Count > 0)
        {
            var r3 = Extra.ExportMeshes(statics, Path.Combine(outDir, "static"), "static", limit, emiDop);
            DumpResults(r3, "static");
        }
        if (wantSound) Extra.ExportSoundsStrong(sounds, outDir);
        if (wantMorph) Extra.ExportMorphsStrong(meshes, morphs, outDir);

        if (wantMesh && meshes.Count + skeletons.Count > 0)
        {
            var meshOut = Path.Combine(outDir, "mesh");
            var meshes2 = limit > 0 ? meshes.Take(limit).ToList() : meshes;
            var session = new ExportSession { MaxDegreeOfParallelism = 4 };
            foreach (var o in meshes2.Concat(skeletons)) { try { session.Add(o); } catch (Exception e) { Console.WriteLine("[queue-err] " + o.Name + " " + e.Message); } }
            Console.WriteLine($"[mesh] queued={session.TotalQueued} -> {meshOut}");
            var r1 = await session.RunAsync(meshOut, new ExportOptions(meshFormat: EMeshFormat.ActorX, exportMaterials: false));
            DumpResults(r1, "mesh");
        }

        if (wantAnim && anims.Count > 0)
        {
            var animOut = Path.Combine(outDir, "anim");
            var anims2 = limit > 0 ? anims.Take(limit).ToList() : anims;
            var session = new ExportSession { MaxDegreeOfParallelism = 4 };
            foreach (var o in anims2) { try { session.Add(o); } catch (Exception e) { Console.WriteLine("[queue-err] " + o.Name + " " + e.Message); } }
            Console.WriteLine($"[anim] queued={session.TotalQueued} -> {animOut}");
            var r2 = await session.RunAsync(animOut, new ExportOptions(meshFormat: EMeshFormat.ActorX, exportMaterials: false));
            DumpResults(r2, "anim");
        }

        foreach (var f in Directory.GetFiles(outDir, "*", SearchOption.AllDirectories).Take(40))
            Console.WriteLine($"[file] {Path.GetRelativePath(outDir, f)} {new FileInfo(f).Length}");
        var totalBytes = Directory.GetFiles(outDir, "*", SearchOption.AllDirectories).Sum(f => new FileInfo(f).Length);
        Console.WriteLine($"[done] filesize={totalBytes / 1048576}MB elapsed={sw.Elapsed.TotalMinutes:F1}min");
        return 0;
    }

    private static int loadLog = 0;
}