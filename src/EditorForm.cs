// "Edit icons" window: pick a Designer (open or saved), set title, subtitle, symbol and colours,
// preview at every size on dark and light backgrounds, then save & apply.

using System;
using System.Collections.Generic;
using System.Drawing;
using System.Windows.Forms;

namespace DesignerIcons
{
    sealed class EditorForm : Form
    {
        sealed class Item
        {
            public string Project, Gateway; // Gateway "" = a saved project-only entry
            public bool Open;
            public override string ToString()
            {
                string where = Gateway.Length > 0 ? Gateway : "any gateway";
                return (Open ? "● " : "   ") + Project + "  —  " + where;
            }
        }

        static readonly string[] Symbols =
        {
            "", "★", "●", "▲", "■", "◆", "♥", "⚑", "⚡", "⚠",
            "⚙", "✔", "✖", "✚", "☁", "⌂", "⌚", "☘", "☢", "☯",
            "♪", "✈", "❄", "⭐", "↻"
        };

        readonly IconSettings settings;
        readonly Func<List<string[]>> getOpenDesigners; // { project, gateway }
        readonly Action applyNow;

        readonly ListBox list = new ListBox();
        readonly RadioButton rbThis = new RadioButton(), rbAny = new RadioButton();
        readonly TextBox tbTitle = new TextBox(), tbSub = new TextBox();
        readonly ComboBox cbSymbol = new ComboBox();
        readonly Button btnMain = new Button(), btnBand = new Button();
        // Per-text font, bold/italic, size (% of the space) and colour, for the title and the subtitle.
        readonly ComboBox cbTitleFont = new ComboBox(), cbSubFont = new ComboBox();
        readonly CheckBox chkTitleBold = new CheckBox(), chkTitleItalic = new CheckBox(), chkSubBold = new CheckBox(), chkSubItalic = new CheckBox();
        readonly NumericUpDown nudTitleSize = new NumericUpDown(), nudSubSize = new NumericUpDown();
        readonly Button btnTitleColor = new Button(), btnSubColor = new Button();
        readonly ToolTip tips = new ToolTip();
        static string[] fontNames;
        readonly PictureBox preview = new PictureBox();
        readonly Button btnSave = new Button(), btnReset = new Button(), btnClose = new Button();
        readonly Label status = new Label();
        readonly Label lblImageName = new Label();
        readonly Button btnImage = new Button(), btnClearImage = new Button();
        string imageSourceName = ""; // original file name, for display only

        Item selected;
        IconStyle style;
        bool loading, dirty;

        public EditorForm(IconSettings settings, Func<List<string[]>> getOpenDesigners, Action applyNow, Icon icon)
        {
            this.settings = settings;
            this.getOpenDesigners = getOpenDesigners;
            this.applyNow = applyNow;

            Text = "Designer Icons";
            Icon = icon;
            Font = new Font("Segoe UI", 9f);
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            AutoScaleMode = AutoScaleMode.Font;
            ClientSize = new Size(900, 524);

            var lblList = new Label { Text = "Designers  (● = open now)", Location = new Point(12, 12), AutoSize = true };
            list.SetBounds(12, 32, 300, 440);
            list.IntegralHeight = false;
            list.SelectedIndexChanged += delegate { OnSelect(); };

            int x = 330, fx = 410, y = 32;
            var lblApplies = new Label { Text = "Applies to", Location = new Point(x, y + 3), AutoSize = true };
            rbThis.Text = "this project on this gateway"; rbThis.SetBounds(fx, y, 220, 22);
            rbAny.Text = "this project on any gateway"; rbAny.SetBounds(fx, y + 22, 220, 22);
            rbThis.CheckedChanged += delegate { Changed(); };
            y += 50;

            // Column headings for the title / subtitle rows.
            var hdrText = new Label { Text = "Text", ForeColor = SystemColors.GrayText, Location = new Point(fx, y), AutoSize = true };
            var hdrFont = new Label { Text = "Font", ForeColor = SystemColors.GrayText, Location = new Point(fx + 76, y), AutoSize = true };
            var hdrStyle = new Label { Text = "Style", ForeColor = SystemColors.GrayText, Location = new Point(fx + 232, y), AutoSize = true };
            var hdrSize = new Label { Text = "Size %", ForeColor = SystemColors.GrayText, Location = new Point(fx + 300, y), AutoSize = true };
            var hdrColor = new Label { Text = "Colour", ForeColor = SystemColors.GrayText, Location = new Point(fx + 366, y), AutoSize = true };
            y += 18;

            var lblTitle = new Label { Text = "Title", Location = new Point(x, y + 3), AutoSize = true };
            tbTitle.MaxLength = 6;
            SetupTextRow(y, tbTitle, cbTitleFont, chkTitleBold, chkTitleItalic, nudTitleSize, btnTitleColor,
                delegate (Color c) { style.TitleColor = c; }, delegate { return style.TitleColor; });
            tips.SetToolTip(tbTitle, "1-3 characters read best");
            y += 32;

            var lblSub = new Label { Text = "Subtitle", Location = new Point(x, y + 3), AutoSize = true };
            tbSub.MaxLength = 10;
            SetupTextRow(y, tbSub, cbSubFont, chkSubBold, chkSubItalic, nudSubSize, btnSubColor,
                delegate (Color c) { style.SubColor = c; }, delegate { return style.SubColor; });
            tips.SetToolTip(tbSub, "Shown in the band from 24px up, e.g. PROD / DEV");
            y += 34;

            var lblSym = new Label { Text = "Symbol", Location = new Point(x, y + 3), AutoSize = true };
            cbSymbol.SetBounds(fx, y, 70, 26);
            cbSymbol.Font = new Font("Segoe UI Symbol", 11f);
            cbSymbol.DropDownStyle = ComboBoxStyle.DropDown;
            cbSymbol.MaxLength = 2;
            foreach (var s in Symbols) cbSymbol.Items.Add(s.Length == 0 ? "(none)" : s);
            cbSymbol.TextChanged += delegate { Changed(); };
            var hintSym = new Label { Text = "corner badge, or the main glyph if Title is empty (uses the title colour)", ForeColor = SystemColors.GrayText, Location = new Point(fx + 78, y + 5), AutoSize = true };
            y += 36;

            var lblColors = new Label { Text = "Colours", Location = new Point(x, y + 6), AutoSize = true };
            SetupColorButton(btnMain, "Background", fx, y, 118, delegate (Color c) { style.Main = c; }, delegate { return style.Main; });
            SetupColorButton(btnBand, "Band", fx + 125, y, 118, delegate (Color c) { style.Band = c; }, delegate { return style.Band; });
            y += 42;

            var lblImage = new Label { Text = "Image", Location = new Point(x, y + 3), AutoSize = true };
            lblImageName.SetBounds(fx, y + 3, 190, 20);
            lblImageName.AutoEllipsis = true;
            btnImage.Text = "Choose...";
            btnImage.SetBounds(fx + 196, y - 1, 84, 26);
            btnImage.Click += delegate { ChooseImage(); };
            btnClearImage.Text = "Clear";
            btnClearImage.SetBounds(fx + 286, y - 1, 64, 26);
            btnClearImage.Click += delegate { SetImage(""); };
            y += 32;

            preview.SetBounds(x, y, 558, 472 - y);
            preview.BorderStyle = BorderStyle.FixedSingle;

            btnReset.Text = "Reset to automatic";
            btnReset.SetBounds(x, 484, 140, 28);
            btnReset.Click += delegate { ResetSelected(); };
            btnSave.Text = "Save && apply";
            btnSave.SetBounds(688, 484, 100, 28);
            btnSave.Click += delegate { SaveSelected(); };
            btnClose.Text = "Close";
            btnClose.SetBounds(796, 484, 92, 28);
            btnClose.Click += delegate { Close(); };
            status.SetBounds(12, 490, 300, 20);
            status.ForeColor = SystemColors.GrayText;

            Controls.AddRange(new Control[] {
                lblList, list, lblApplies, rbThis, rbAny, hdrText, hdrFont, hdrStyle, hdrSize, hdrColor,
                lblTitle, tbTitle, cbTitleFont, chkTitleBold, chkTitleItalic, nudTitleSize, btnTitleColor,
                lblSub, tbSub, cbSubFont, chkSubBold, chkSubItalic, nudSubSize, btnSubColor,
                lblSym, cbSymbol, hintSym, lblColors, btnMain, btnBand,
                lblImage, lblImageName, btnImage, btnClearImage, preview, btnReset, btnSave, btnClose, status });
            AcceptButton = btnSave;
            CancelButton = btnClose;

            FormClosing += delegate (object s, FormClosingEventArgs e) { if (!ConfirmDiscard()) e.Cancel = true; };
            RefreshList(null);
        }

        // ---- list ------------------------------------------------------------

        void RefreshList(Item keep)
        {
            settings.ReloadIfChanged();
            var items = new List<Item>();
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var d in getOpenDesigners())
            {
                if (!seen.Add(d[1] + "/" + d[0])) continue;
                items.Add(new Item { Project = d[0], Gateway = d[1], Open = true });
            }
            foreach (var key in settings.Keys)
            {
                int slash = key.LastIndexOf('/');
                var it = slash > 0
                    ? new Item { Project = key.Substring(slash + 1), Gateway = key.Substring(0, slash) }
                    : new Item { Project = key, Gateway = "" };
                if (seen.Contains(it.Gateway + "/" + it.Project)) continue;
                if (it.Gateway.Length == 0 && items.Exists(i => i.Open && string.Equals(i.Project, it.Project, StringComparison.OrdinalIgnoreCase))) continue;
                seen.Add(it.Gateway + "/" + it.Project);
                items.Add(it);
            }

            list.BeginUpdate();
            list.Items.Clear();
            foreach (var i in items) list.Items.Add(i);
            list.EndUpdate();

            int idx = 0;
            if (keep != null)
                for (int i = 0; i < items.Count; i++)
                    if (items[i].Project == keep.Project && items[i].Gateway == keep.Gateway) idx = i;
            selected = null;
            if (items.Count > 0) list.SelectedIndex = idx;
            else { SetEditorEnabled(false); status.Text = "No Designers open and nothing saved yet."; }
        }

        void OnSelect()
        {
            var item = list.SelectedItem as Item;
            if (item == null || item == selected) return;
            if (selected != null && !ConfirmDiscard()) { Reselect(selected); return; }
            selected = item;
            LoadItem();
        }

        void Reselect(Item item)
        {
            for (int i = 0; i < list.Items.Count; i++)
                if (list.Items[i] == item) { list.SelectedIndex = i; return; }
        }

        void LoadItem()
        {
            loading = true;
            SetEditorEnabled(true);
            style = settings.Resolve(selected.Project, selected.Gateway);
            string key = settings.MatchKey(selected.Project, selected.Gateway);
            bool anyGateway = selected.Gateway.Length == 0 || (key != null && key.IndexOf('/') < 0);
            rbAny.Checked = anyGateway;
            rbThis.Checked = !anyGateway;
            rbThis.Enabled = selected.Gateway.Length > 0;
            tbTitle.Text = style.Title;
            tbSub.Text = style.Subtitle;
            cbSymbol.Text = style.Symbol.Length == 0 ? "(none)" : style.Symbol;
            cbTitleFont.Text = style.TitleFont;
            chkTitleBold.Checked = (style.TitleStyle & FontStyle.Bold) != 0;
            chkTitleItalic.Checked = (style.TitleStyle & FontStyle.Italic) != 0;
            nudTitleSize.Value = Math.Max(nudTitleSize.Minimum, Math.Min(nudTitleSize.Maximum, style.TitleSize));
            cbSubFont.Text = style.SubFont;
            chkSubBold.Checked = (style.SubStyle & FontStyle.Bold) != 0;
            chkSubItalic.Checked = (style.SubStyle & FontStyle.Italic) != 0;
            nudSubSize.Value = Math.Max(nudSubSize.Minimum, Math.Min(nudSubSize.Maximum, style.SubSize));
            UpdateColorButtons();
            imageSourceName = "";
            UpdateImageControls();
            status.Text = key == null ? "Automatic style (not saved)" : "Saved as [" + key + "]";
            loading = false;
            dirty = false;
            btnSave.Enabled = false;
            btnReset.Enabled = key != null;
            DrawPreview();
        }

        void SetEditorEnabled(bool on)
        {
            foreach (Control c in new Control[] { rbThis, rbAny, btnSave, btnReset, btnImage, btnClearImage })
                c.Enabled = on;
            foreach (Control c in DrawingControls) c.Enabled = on;
        }

        /// Controls that only matter for a drawn icon (disabled while a custom image is set).
        Control[] DrawingControls
        {
            get
            {
                return new Control[] {
                    tbTitle, cbTitleFont, chkTitleBold, chkTitleItalic, nudTitleSize, btnTitleColor,
                    tbSub, cbSubFont, chkSubBold, chkSubItalic, nudSubSize, btnSubColor,
                    cbSymbol, btnMain, btnBand };
            }
        }

        /// One row of text settings: text, font, bold, italic, size %, colour.
        void SetupTextRow(int y, TextBox tb, ComboBox font, CheckBox bold, CheckBox italic, NumericUpDown size, Button color,
            Action<Color> setColor, Func<Color> getColor)
        {
            const int fx = 410;
            tb.SetBounds(fx, y, 70, 23);
            tb.TextChanged += delegate { Changed(); };

            font.SetBounds(fx + 76, y, 150, 23);
            font.DropDownStyle = ComboBoxStyle.DropDown;
            font.AutoCompleteMode = AutoCompleteMode.SuggestAppend;
            font.AutoCompleteSource = AutoCompleteSource.ListItems;
            font.Items.AddRange(FontNames());
            font.TextChanged += delegate { Changed(); };

            bold.Text = "B";
            bold.Font = new Font("Segoe UI", 9f, FontStyle.Bold);
            italic.Text = "I";
            italic.Font = new Font("Segoe UI", 9f, FontStyle.Italic);
            foreach (var c in new[] { bold, italic })
            {
                c.Appearance = Appearance.Button;
                c.TextAlign = ContentAlignment.MiddleCenter;
                c.CheckedChanged += delegate { Changed(); };
            }
            bold.SetBounds(fx + 232, y - 1, 30, 25);
            italic.SetBounds(fx + 264, y - 1, 30, 25);
            tips.SetToolTip(bold, "Bold");
            tips.SetToolTip(italic, "Italic");

            size.SetBounds(fx + 300, y, 58, 23);
            size.Minimum = 20;
            size.Maximum = 150;
            size.Increment = 5;
            size.Value = 100;
            size.ValueChanged += delegate { Changed(); };
            tips.SetToolTip(size, "Percent of the space available: 100 fills it, more may overflow");

            SetupColorButton(color, "", fx + 366, y - 1, 70, setColor, getColor);
            color.Height = 25;
        }

        static string[] FontNames()
        {
            if (fontNames == null)
            {
                var names = new List<string>();
                using (var fonts = new System.Drawing.Text.InstalledFontCollection())
                    foreach (var f in fonts.Families) names.Add(f.Name);
                fontNames = names.ToArray();
            }
            return fontNames;
        }

        // ---- custom image ----------------------------------------------------

        void ChooseImage()
        {
            using (var dlg = new OpenFileDialog())
            {
                dlg.Title = "Choose an icon image (square PNG, 256px recommended)";
                dlg.Filter = "Images (*.png;*.ico;*.bmp;*.jpg)|*.png;*.ico;*.bmp;*.jpg;*.jpeg|All files (*.*)|*.*";
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                try
                {
                    string name = IconRenderer.ImportImage(dlg.FileName);
                    imageSourceName = System.IO.Path.GetFileName(dlg.FileName);
                    SetImage(name);
                }
                catch (Exception ex)
                {
                    MessageBox.Show(this, "Could not use that file:\n" + ex.Message, "Designer Icons", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                }
            }
        }

        void SetImage(string name)
        {
            if (style == null) return;
            style.Image = name;
            if (name.Length == 0) imageSourceName = "";
            UpdateImageControls();
            dirty = true;
            btnSave.Enabled = true;
            DrawPreview();
        }

        /// An image replaces the drawn icon, so the drawing controls are disabled while one is set.
        void UpdateImageControls()
        {
            bool has = !string.IsNullOrEmpty(style.Image);
            lblImageName.Text = has ? (imageSourceName.Length > 0 ? imageSourceName : style.Image) : "(none - icon is drawn)";
            lblImageName.ForeColor = has ? SystemColors.ControlText : SystemColors.GrayText;
            btnClearImage.Enabled = has;
            foreach (Control c in DrawingControls) c.Enabled = !has;
        }

        // ---- editing ---------------------------------------------------------

        void Changed()
        {
            if (loading || style == null) return;
            style.Title = tbTitle.Text.Trim();
            style.Subtitle = tbSub.Text.Trim();
            var sym = cbSymbol.Text.Trim();
            style.Symbol = sym == "(none)" ? "" : sym;
            style.TitleFont = cbTitleFont.Text.Trim().Length > 0 ? cbTitleFont.Text.Trim() : "Segoe UI";
            style.TitleStyle = (chkTitleBold.Checked ? FontStyle.Bold : 0) | (chkTitleItalic.Checked ? FontStyle.Italic : 0);
            style.TitleSize = (int)nudTitleSize.Value;
            style.SubFont = cbSubFont.Text.Trim().Length > 0 ? cbSubFont.Text.Trim() : "Segoe UI";
            style.SubStyle = (chkSubBold.Checked ? FontStyle.Bold : 0) | (chkSubItalic.Checked ? FontStyle.Italic : 0);
            style.SubSize = (int)nudSubSize.Value;
            dirty = true;
            btnSave.Enabled = true;
            DrawPreview();
        }

        void SetupColorButton(Button b, string label, int x, int y, int width, Action<Color> set, Func<Color> get)
        {
            b.Text = label;
            b.SetBounds(x, y, width, 32);
            b.FlatStyle = FlatStyle.Flat;
            b.Click += delegate
            {
                using (var dlg = new ColorDialog { FullOpen = true, AnyColor = true, Color = get() })
                {
                    if (dlg.ShowDialog(this) != DialogResult.OK) return;
                    set(dlg.Color);
                    UpdateColorButtons();
                    dirty = true;
                    btnSave.Enabled = true;
                    DrawPreview();
                }
            };
        }

        void UpdateColorButtons()
        {
            PaintSwatch(btnMain, style.Main);
            PaintSwatch(btnBand, style.Band);
            PaintSwatch(btnTitleColor, style.TitleColor);
            PaintSwatch(btnSubColor, style.SubColor);
        }

        static void PaintSwatch(Button b, Color c)
        {
            b.BackColor = c;
            b.ForeColor = (c.R * 299 + c.G * 587 + c.B * 114) / 1000 > 140 ? Color.Black : Color.White;
            b.FlatAppearance.BorderColor = Color.Gray;
        }

        bool ConfirmDiscard()
        {
            if (!dirty || selected == null) return true;
            var r = MessageBox.Show(this, "Save changes to " + selected.Project + "?", "Designer Icons",
                MessageBoxButtons.YesNoCancel, MessageBoxIcon.Question);
            if (r == DialogResult.Cancel) return false;
            if (r == DialogResult.Yes) SaveCore();
            dirty = false;
            return true;
        }

        void SaveSelected()
        {
            SaveCore();
            RefreshList(selected);
        }

        void SaveCore()
        {
            if (selected == null || style == null) return;
            string full = selected.Gateway + "/" + selected.Project;
            if (rbAny.Checked || selected.Gateway.Length == 0)
            {
                if (selected.Gateway.Length > 0) settings.Remove(full);
                settings.Set(selected.Project, style);
            }
            else settings.Set(full, style);
            settings.Save();
            dirty = false;
            applyNow();
        }

        void ResetSelected()
        {
            if (selected == null) return;
            if (selected.Gateway.Length > 0) settings.Remove(selected.Gateway + "/" + selected.Project);
            if (rbAny.Checked || selected.Gateway.Length == 0) settings.Remove(selected.Project);
            settings.Save();
            dirty = false;
            applyNow();
            RefreshList(selected);
        }

        // ---- preview ---------------------------------------------------------

        void DrawPreview()
        {
            int w = preview.ClientSize.Width, h = preview.ClientSize.Height;
            var bmp = new Bitmap(w, h);
            using (var g = Graphics.FromImage(bmp))
            {
                g.Clear(Color.FromArgb(243, 243, 243));
                using (var dark = new SolidBrush(Color.FromArgb(32, 32, 32))) g.FillRectangle(dark, 0, 0, w, h / 2);

                // Large preview on the left, then the real sizes at 1:1 on dark and light.
                using (var big = IconRenderer.Draw(128, style)) g.DrawImage(big, 12, (h - 128) / 2, 128, 128);
                int x = 160;
                int[] sizes = { 64, 48, 32, 24, 16 };
                using (var f = new Font("Segoe UI", 7.5f))
                {
                    foreach (int s in sizes)
                    {
                        using (var img = IconRenderer.Draw(s, style))
                        {
                            g.DrawImage(img, x, h / 4 - s / 2, s, s);
                            g.DrawImage(img, x, 3 * h / 4 - s / 2, s, s);
                        }
                        g.DrawString(s.ToString(), f, Brushes.Gray, x, h / 2 - 7);
                        x += s + 18;
                    }
                }
            }
            var old = preview.Image;
            preview.Image = bmp;
            if (old != null) old.Dispose();
        }
    }
}
