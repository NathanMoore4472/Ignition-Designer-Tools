// Icon styles, the icons.ini settings file, and the renderer.
// C# 5 (.NET Framework 4 compiler that ships with Windows).

using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

namespace DesignerIcons
{
    sealed class IconStyle
    {
        public string Title = "";
        public string Subtitle = "";
        public string Symbol = "";
        public Color Main = Color.SlateBlue;
        public Color Band = Color.Orange;
        /// Title text (and symbol) colour, font, style and size (percent of the space available).
        public Color TitleColor = Color.White;
        public string TitleFont = "Segoe UI";
        public FontStyle TitleStyle = FontStyle.Bold;
        public int TitleSize = 100;
        /// Subtitle text colour, font, style and size (percent of the band's space).
        public Color SubColor = Color.White;
        public string SubFont = "Segoe UI";
        public FontStyle SubStyle = FontStyle.Bold;
        public int SubSize = 100;
        /// File name in the images folder. When set (and present) the image replaces the drawn icon.
        public string Image = "";

        public IconStyle Clone() { return (IconStyle)MemberwiseClone(); }

        public string Signature()
        {
            return "r3|" + Title + "|" + Subtitle + "|" + Symbol + "|" + Util.Rgb(Main) + Util.Rgb(Band) + "|" +
                Util.Rgb(TitleColor) + TitleFont + (int)TitleStyle + "/" + TitleSize + "|" +
                Util.Rgb(SubColor) + SubFont + (int)SubStyle + "/" + SubSize + "|" + Image;
        }

        public static string StyleName(FontStyle s)
        {
            bool b = (s & FontStyle.Bold) != 0, i = (s & FontStyle.Italic) != 0;
            return b && i ? "bold italic" : b ? "bold" : i ? "italic" : "regular";
        }

        public static FontStyle ParseStyle(string v)
        {
            v = (v ?? "").ToLowerInvariant();
            var s = FontStyle.Regular;
            if (v.Contains("bold")) s |= FontStyle.Bold;
            if (v.Contains("italic")) s |= FontStyle.Italic;
            return s;
        }

        /// Automatic style: colours from the gateway/project hash, title from the project name.
        public static IconStyle Default(string project, string gateway)
        {
            var s = new IconStyle();
            s.Title = DefaultTitle(project);
            s.Main = Util.Hsb(Util.Hue(gateway + "/" + project), 0.70f, 0.65f);
            s.Band = Util.Hsb(Util.Hue(gateway), 0.85f, 0.95f);
            return s;
        }

        // "DataGateway05_06" -> "D06", "nathan" -> "NA", "MyProject" -> "MP"
        public static string DefaultTitle(string project)
        {
            if (string.IsNullOrEmpty(project)) return "?";
            var words = Regex.Matches(project, "[A-Z]?[a-z]+|[A-Z]+(?![a-z])");
            var nums = Regex.Matches(project, "[0-9]+");
            string letters;
            if (words.Count >= 2) letters = "" + words[0].Value[0] + words[1].Value[0];
            else if (words.Count == 1) letters = words[0].Value.Substring(0, Math.Min(2, words[0].Value.Length));
            else letters = project.Substring(0, Math.Min(2, project.Length));
            letters = letters.ToUpperInvariant();
            if (nums.Count > 0 && letters.Length > 0)
            {
                string n = nums[nums.Count - 1].Value;
                if (n.Length > 2) n = n.Substring(n.Length - 2);
                return letters.Substring(0, 1) + n;
            }
            return letters;
        }
    }

    /// bin\icons.ini: one section per "Gateway/Project" or "Project", e.g.
    ///   [Ignition-aldibvis05/DataGateway05_06]
    ///   title=D06  subtitle=PROD  symbol=★  background=4932A6  band=F2248F  text=FFFFFF
    sealed class IconSettings
    {
        readonly string path;
        DateTime stamp = DateTime.MinValue;
        readonly Dictionary<string, Dictionary<string, string>> sections =
            new Dictionary<string, Dictionary<string, string>>(StringComparer.OrdinalIgnoreCase);

        public IconSettings(string path) { this.path = path; }

        public IEnumerable<string> Keys { get { return new List<string>(sections.Keys); } }
        public bool Has(string key) { return sections.ContainsKey(key); }

        /// Imports a v1 labels.txt ("Key = LABEL" lines) once.
        public void MigrateLabels(string labelsPath)
        {
            if (File.Exists(path) || !File.Exists(labelsPath)) return;
            foreach (var raw in File.ReadAllLines(labelsPath))
            {
                var line = raw.Trim();
                if (line.Length == 0 || line.StartsWith("#")) continue;
                int eq = line.IndexOf('=');
                if (eq <= 0) continue;
                var k = line.Substring(0, eq).Trim();
                var v = line.Substring(eq + 1).Trim();
                if (k.Length > 0 && v.Length > 0) Section(k)["title"] = v;
            }
            Save();
            try { File.Move(labelsPath, labelsPath + ".old"); } catch { }
        }

        public bool ReloadIfChanged()
        {
            if (!File.Exists(path)) return false;
            var t = File.GetLastWriteTimeUtc(path);
            if (t == stamp) return false;
            stamp = t;
            sections.Clear();
            Dictionary<string, string> cur = null;
            foreach (var raw in File.ReadAllLines(path, Encoding.UTF8))
            {
                var line = raw.Trim();
                if (line.Length == 0 || line.StartsWith("#") || line.StartsWith(";")) continue;
                if (line.StartsWith("[") && line.EndsWith("]")) { cur = Section(line.Substring(1, line.Length - 2).Trim()); continue; }
                int eq = line.IndexOf('=');
                if (cur == null || eq <= 0) continue;
                cur[line.Substring(0, eq).Trim().ToLowerInvariant()] = line.Substring(eq + 1).Trim();
            }
            return true;
        }

        public void Save()
        {
            var sb = new StringBuilder();
            sb.AppendLine("# Designer Icons settings. Edit with the tray menu > Edit icons..., or by hand.");
            sb.AppendLine("# [Gateway/Project] applies to one project on one gateway; [Project] to that project on any gateway.");
            sb.AppendLine("# Keys: title, subtitle, symbol, background, band (colours as RRGGBB),");
            sb.AppendLine("#       titlecolor/font/style/size and subtitlecolor/font/style/size");
            sb.AppendLine("#       (style: regular, bold, italic, bold italic; size: percent of the space, 20-150),");
            sb.AppendLine("#       image (a PNG in bin\\images that replaces the drawn icon).");
            foreach (var kv in sections)
            {
                sb.AppendLine();
                sb.AppendLine("[" + kv.Key + "]");
                foreach (var f in kv.Value) sb.AppendLine(f.Key + "=" + f.Value);
            }
            File.WriteAllText(path, sb.ToString(), new UTF8Encoding(false));
            stamp = File.GetLastWriteTimeUtc(path);
        }

        public void Set(string key, IconStyle s)
        {
            var d = Section(key);
            d.Clear();
            d["title"] = s.Title;
            d["subtitle"] = s.Subtitle;
            d["symbol"] = s.Symbol;
            d["background"] = Util.Rgb(s.Main);
            d["band"] = Util.Rgb(s.Band);
            d["titlecolor"] = Util.Rgb(s.TitleColor);
            d["titlefont"] = s.TitleFont;
            d["titlestyle"] = IconStyle.StyleName(s.TitleStyle);
            d["titlesize"] = s.TitleSize.ToString();
            d["subtitlecolor"] = Util.Rgb(s.SubColor);
            d["subtitlefont"] = s.SubFont;
            d["subtitlestyle"] = IconStyle.StyleName(s.SubStyle);
            d["subtitlesize"] = s.SubSize.ToString();
            if (!string.IsNullOrEmpty(s.Image)) d["image"] = s.Image;
        }

        public void Remove(string key) { sections.Remove(key); }

        /// Which saved key applies: "Gateway/Project" first, then "Project"; null if none.
        public string MatchKey(string project, string gateway)
        {
            if (sections.ContainsKey(gateway + "/" + project)) return gateway + "/" + project;
            if (sections.ContainsKey(project)) return project;
            return null;
        }

        public IconStyle Resolve(string project, string gateway)
        {
            var s = IconStyle.Default(project, gateway);
            var key = MatchKey(project, gateway);
            if (key == null) return s;
            var d = sections[key];
            string v;
            if (d.TryGetValue("title", out v)) s.Title = v;
            if (d.TryGetValue("subtitle", out v)) s.Subtitle = v;
            if (d.TryGetValue("symbol", out v)) s.Symbol = v;
            if (d.TryGetValue("image", out v)) s.Image = v;
            Color c;
            if (d.TryGetValue("background", out v) && Util.TryColor(v, out c)) s.Main = c;
            if (d.TryGetValue("band", out v) && Util.TryColor(v, out c)) s.Band = c;
            // "text" (older files) sets both colours; the specific keys win.
            if (d.TryGetValue("text", out v) && Util.TryColor(v, out c)) { s.TitleColor = c; s.SubColor = c; }
            if (d.TryGetValue("titlecolor", out v) && Util.TryColor(v, out c)) s.TitleColor = c;
            if (d.TryGetValue("subtitlecolor", out v) && Util.TryColor(v, out c)) s.SubColor = c;
            if (d.TryGetValue("titlefont", out v) && v.Length > 0) s.TitleFont = v;
            if (d.TryGetValue("subtitlefont", out v) && v.Length > 0) s.SubFont = v;
            if (d.TryGetValue("titlestyle", out v)) s.TitleStyle = IconStyle.ParseStyle(v);
            if (d.TryGetValue("subtitlestyle", out v)) s.SubStyle = IconStyle.ParseStyle(v);
            int n;
            if (d.TryGetValue("titlesize", out v) && int.TryParse(v, out n)) s.TitleSize = Math.Max(20, Math.Min(150, n));
            if (d.TryGetValue("subtitlesize", out v) && int.TryParse(v, out n)) s.SubSize = Math.Max(20, Math.Min(150, n));
            return s;
        }

        Dictionary<string, string> Section(string key)
        {
            Dictionary<string, string> d;
            if (!sections.TryGetValue(key, out d))
            {
                d = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                sections[key] = d;
            }
            return d;
        }
    }

    static class IconRenderer
    {
        public static readonly int[] Sizes = { 16, 20, 24, 32, 40, 48, 64, 128, 256 };
        static readonly FontFamily DefaultFont = Pick("Segoe UI", FontFamily.GenericSansSerif);
        static readonly FontFamily SymbolFont = Pick("Segoe UI Symbol", FontFamily.GenericSansSerif);
        static readonly Dictionary<string, FontFamily> fonts = new Dictionary<string, FontFamily>(StringComparer.OrdinalIgnoreCase);

        static FontFamily Pick(string name, FontFamily fallback)
        {
            try { return new FontFamily(name); } catch { return fallback; }
        }

        /// The named font if it's installed, otherwise Segoe UI.
        static FontFamily Family(string name)
        {
            if (string.IsNullOrEmpty(name)) return DefaultFont;
            FontFamily f;
            if (!fonts.TryGetValue(name, out f)) { f = Pick(name, DefaultFont); fonts[name] = f; }
            return f;
        }

        /// The requested style if the font has it, otherwise the closest one it does have.
        static FontStyle Supported(FontFamily f, FontStyle want)
        {
            foreach (var s in new[] { want, want & ~FontStyle.Italic, want & ~FontStyle.Bold, FontStyle.Regular, FontStyle.Bold, FontStyle.Italic })
                if (f.IsStyleAvailable(s)) return s;
            return want;
        }

        /// Writes <dir>\<hash>-<size>.png for every size (if not there yet); returns the prefix.
        public static string EnsurePngs(string dir, IconStyle s)
        {
            Directory.CreateDirectory(dir);
            string prefix = Path.Combine(dir, Util.Md5(s.Signature()).Substring(0, 12));
            if (File.Exists(prefix + "-256.png")) return prefix;
            foreach (var size in Sizes)
                using (var bmp = Draw(size, s))
                    bmp.Save(prefix + "-" + size + ".png", ImageFormat.Png);
            return prefix;
        }

        /// Folder holding custom images (set by the tray app at startup).
        public static string ImageDir = "";
        static readonly Dictionary<string, Bitmap> imageCache = new Dictionary<string, Bitmap>(StringComparer.OrdinalIgnoreCase);

        /// Copies a user's image into the images folder under a content-hash name; returns that name.
        public static string ImportImage(string sourcePath)
        {
            byte[] bytes = File.ReadAllBytes(sourcePath);
            using (var ms = new MemoryStream(bytes))
            using (var test = System.Drawing.Image.FromStream(ms)) { } // throws if not an image
            Directory.CreateDirectory(ImageDir);
            string name = Util.Md5(Convert.ToBase64String(bytes)).Substring(0, 12) + Path.GetExtension(sourcePath).ToLowerInvariant();
            string dest = Path.Combine(ImageDir, name);
            if (!File.Exists(dest)) File.WriteAllBytes(dest, bytes);
            return name;
        }

        static Bitmap LoadImage(string name)
        {
            if (string.IsNullOrEmpty(name) || string.IsNullOrEmpty(ImageDir)) return null;
            string path = Path.Combine(ImageDir, name);
            Bitmap bmp;
            if (imageCache.TryGetValue(path, out bmp)) return bmp;
            if (!File.Exists(path)) return null;
            try
            {
                // Copy into memory so the file isn't kept locked.
                using (var ms = new MemoryStream(File.ReadAllBytes(path)))
                using (var img = System.Drawing.Image.FromStream(ms))
                    bmp = new Bitmap(img);
            }
            catch { return null; }
            imageCache[path] = bmp;
            return bmp;
        }

        /// Multi-size .ico (classic 32-bit DIB entries, PNG for 256px) with the taskbar's sizes at
        /// 100/125/150/200% scaling (24/30/36/48), so Windows can pick an exact match.
        public static string EnsureIco(string dir, IconStyle s)
        {
            Directory.CreateDirectory(dir);
            string path = Path.Combine(dir, Util.Md5(s.Signature()).Substring(0, 12) + ".ico");
            if (File.Exists(path)) return path;
            int[] sizes = { 16, 20, 24, 30, 32, 36, 40, 48, 64, 256 };
            var data = new List<byte[]>();
            foreach (var size in sizes)
                using (var bmp = Draw(size, s))
                {
                    if (size >= 256)
                        using (var ms = new MemoryStream()) { bmp.Save(ms, ImageFormat.Png); data.Add(ms.ToArray()); }
                    else data.Add(ToDib(bmp));
                }
            using (var fs = new FileStream(path, FileMode.Create, FileAccess.Write))
            using (var w = new BinaryWriter(fs))
            {
                w.Write((ushort)0); w.Write((ushort)1); w.Write((ushort)sizes.Length);
                int offset = 6 + 16 * sizes.Length;
                for (int i = 0; i < sizes.Length; i++)
                {
                    byte dim = (byte)(sizes[i] >= 256 ? 0 : sizes[i]);
                    w.Write(dim); w.Write(dim); w.Write((byte)0); w.Write((byte)0);
                    w.Write((ushort)1); w.Write((ushort)32);
                    w.Write(data[i].Length); w.Write(offset);
                    offset += data[i].Length;
                }
                foreach (var d in data) w.Write(d);
            }
            return path;
        }

        // BITMAPINFOHEADER + bottom-up BGRA pixels + empty AND mask.
        static byte[] ToDib(Bitmap bmp)
        {
            int n = bmp.Width, maskStride = ((n + 31) / 32) * 4;
            using (var ms = new MemoryStream())
            using (var w = new BinaryWriter(ms))
            {
                w.Write(40); w.Write(n); w.Write(n * 2);
                w.Write((ushort)1); w.Write((ushort)32);
                w.Write(0); w.Write(n * n * 4 + maskStride * n);
                w.Write(0); w.Write(0); w.Write(0); w.Write(0);
                for (int y = n - 1; y >= 0; y--)
                    for (int x = 0; x < n; x++)
                    {
                        var c = bmp.GetPixel(x, y);
                        w.Write(c.B); w.Write(c.G); w.Write(c.R); w.Write(c.A);
                    }
                w.Write(new byte[maskStride * n]);
                return ms.ToArray();
            }
        }

        public static Bitmap Draw(int size, IconStyle s)
        {
            var bmp = new Bitmap(size, size, PixelFormat.Format32bppArgb);
            var custom = LoadImage(s.Image);
            if (custom != null)
            {
                using (var g = Graphics.FromImage(bmp))
                {
                    g.Clear(Color.Transparent);
                    g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                    g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                    g.CompositingQuality = CompositingQuality.HighQuality;
                    // Fit inside the square, keeping the aspect ratio.
                    float scale = Math.Min((float)size / custom.Width, (float)size / custom.Height);
                    float w = custom.Width * scale, h = custom.Height * scale;
                    using (var attr = new ImageAttributes())
                    {
                        attr.SetWrapMode(WrapMode.TileFlipXY); // no dark fringe at the edges
                        g.DrawImage(custom, new Rectangle((int)Math.Round((size - w) / 2), (int)Math.Round((size - h) / 2), (int)Math.Round(w), (int)Math.Round(h)),
                            0, 0, custom.Width, custom.Height, GraphicsUnit.Pixel, attr);
                    }
                }
                return bmp;
            }
            using (var g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                g.Clear(Color.Transparent);

                bool big = size >= 32;
                // Subtitles from 24px up: the stand-in taskbar buttons use an exact 24px icon.
                bool hasSub = size >= 24 && !string.IsNullOrEmpty(s.Subtitle);
                bool hasTitle = !string.IsNullOrEmpty(s.Title);
                bool hasSymbol = !string.IsNullOrEmpty(s.Symbol);

                float d = Math.Max(4, size / 4f);
                // Below 32px the band gets a bigger share so the subtitle stays legible.
                int bandH = hasSub ? (int)Math.Round(size * (big ? 0.30 : 0.38)) : Math.Max(3, size / 5);
                float mainH = size - bandH;

                using (var shape = RoundRect(0, 0, size, size, d))
                {
                    using (var br = new SolidBrush(s.Main)) g.FillPath(br, shape);
                    g.SetClip(new RectangleF(0, mainH, size, bandH));
                    using (var br = new SolidBrush(s.Band)) g.FillPath(br, shape);
                    g.ResetClip();
                }

                var titleFam = Family(s.TitleFont);
                var subFam = Family(s.SubFont);

                if (hasSub)
                {
                    float pad = big ? 0.2f : 0.16f; // tighter at small sizes so the text gets more pixels
                    Fit(g, s.Subtitle, subFam, Supported(subFam, s.SubStyle),
                        new RectangleF(size * 0.06f, mainH + bandH * pad, size * 0.88f, bandH * (1f - 2 * pad)), s.SubColor, s.SubSize);
                }

                if (hasTitle)
                {
                    bool badge = hasSymbol && big;
                    RectangleF tb;
                    if (badge)
                    {
                        // Title sits below the corner badge.
                        float top = size * 0.40f, bottom = mainH * 0.90f;
                        tb = new RectangleF(size * 0.09f, top, size * 0.82f, Math.Max(2f, bottom - top));
                    }
                    else
                    {
                        float h = mainH * 0.58f;
                        tb = new RectangleF(size * 0.09f, (mainH - h) / 2f, size * 0.82f, h);
                    }
                    Fit(g, s.Title, titleFam, Supported(titleFam, s.TitleStyle), tb, s.TitleColor, s.TitleSize);
                    if (badge)
                    {
                        float r = size * 0.19f, cx = size - r - size * 0.04f, cy = r + size * 0.04f;
                        using (var br = new SolidBrush(s.Band)) g.FillEllipse(br, cx - r, cy - r, 2 * r, 2 * r);
                        Fit(g, s.Symbol, SymbolFont, FontStyle.Regular,
                            new RectangleF(cx - r * 0.62f, cy - r * 0.62f, r * 1.24f, r * 1.24f), s.TitleColor, 100);
                    }
                }
                else if (hasSymbol)
                {
                    float h = mainH * 0.62f;
                    Fit(g, s.Symbol, SymbolFont, FontStyle.Regular,
                        new RectangleF((size - h) / 2f, (mainH - h) / 2f, h, h), s.TitleColor, s.TitleSize);
                }
            }
            return bmp;
        }

        /// Draws text as an outline scaled to fill the box (times sizePercent / 100), centred on its
        /// visible bounds. Above 100% the text may run past the box.
        static void Fit(Graphics g, string text, FontFamily fam, FontStyle style, RectangleF box, Color color, int sizePercent)
        {
            if (box.Width <= 0 || box.Height <= 0) return;
            using (var path = new GraphicsPath())
            {
                try { path.AddString(text, fam, (int)style, 100f, PointF.Empty, StringFormat.GenericTypographic); }
                catch (ArgumentException) { path.AddString(text, DefaultFont, (int)FontStyle.Bold, 100f, PointF.Empty, StringFormat.GenericTypographic); }
                var b = path.GetBounds();
                if (b.Width <= 0 || b.Height <= 0) return;
                float scale = Math.Min(box.Width / b.Width, box.Height / b.Height) * sizePercent / 100f;
                using (var m = new Matrix())
                {
                    m.Translate(box.X + (box.Width - b.Width * scale) / 2f, box.Y + (box.Height - b.Height * scale) / 2f);
                    m.Scale(scale, scale);
                    m.Translate(-b.X, -b.Y);
                    path.Transform(m);
                }
                using (var br = new SolidBrush(color)) g.FillPath(br, path);
            }
        }

        static GraphicsPath RoundRect(float x, float y, float w, float h, float d)
        {
            var p = new GraphicsPath();
            p.AddArc(x, y, d, d, 180, 90);
            p.AddArc(x + w - d, y, d, d, 270, 90);
            p.AddArc(x + w - d, y + h - d, d, d, 0, 90);
            p.AddArc(x, y + h - d, d, d, 90, 90);
            p.CloseFigure();
            return p;
        }
    }

    static class Util
    {
        public static string Rgb(Color c) { return c.R.ToString("X2") + c.G.ToString("X2") + c.B.ToString("X2"); }

        public static bool TryColor(string hex, out Color c)
        {
            c = Color.Empty;
            hex = (hex ?? "").Trim().TrimStart('#');
            int v;
            if (hex.Length != 6 || !int.TryParse(hex, System.Globalization.NumberStyles.HexNumber, null, out v)) return false;
            c = Color.FromArgb(255, (v >> 16) & 255, (v >> 8) & 255, v & 255);
            return true;
        }

        public static string Md5(string s)
        {
            using (var md5 = MD5.Create())
            {
                var sb = new StringBuilder();
                foreach (var x in md5.ComputeHash(Encoding.UTF8.GetBytes(s))) sb.Append(x.ToString("x2"));
                return sb.ToString();
            }
        }

        // Same as the Script Console test: first 8 hex chars of md5, mod 360.
        public static float Hue(string s)
        {
            uint v = Convert.ToUInt32(Md5(s).Substring(0, 8), 16);
            return (v % 360) / 360f;
        }

        // Port of java.awt.Color.HSBtoRGB so colours match the Jython test.
        public static Color Hsb(float hue, float sat, float bri)
        {
            int r = 0, g = 0, b = 0;
            if (sat == 0) { r = g = b = C(bri); }
            else
            {
                float h = (hue - (float)Math.Floor(hue)) * 6f;
                float f = h - (float)Math.Floor(h);
                float p = bri * (1f - sat), q = bri * (1f - sat * f), t = bri * (1f - sat * (1f - f));
                switch ((int)h)
                {
                    case 0: r = C(bri); g = C(t); b = C(p); break;
                    case 1: r = C(q); g = C(bri); b = C(p); break;
                    case 2: r = C(p); g = C(bri); b = C(t); break;
                    case 3: r = C(p); g = C(q); b = C(bri); break;
                    case 4: r = C(t); g = C(p); b = C(bri); break;
                    case 5: r = C(bri); g = C(p); b = C(q); break;
                }
            }
            return Color.FromArgb(255, r, g, b);
        }
        static int C(float v) { return (int)(v * 255f + 0.5f); }
    }
}
