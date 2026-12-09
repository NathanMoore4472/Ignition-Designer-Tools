# Designer Tools module

An Ignition module that adds tools to the Designer itself (the Java/Swing side: tag browser, menus, docked panels).
The scripts in `../scripts` only reach the Perspective view editor's web page.

Requires Ignition 8.3 or later (tested build against the 8.3.11 SDK; the APIs it uses are unchanged in 2027.x).

## What it adds

In the **Tag Browser right-click menu**:

| Item | What it does |
|---|---|
| Copy value > Value | Reads the selected tags and copies their values (what `system.tag.readBlocking(...)[0].value` gives), one per line. Datasets are copied as tab-separated text with a header row, so they paste straight into Excel |
| Copy value > Qualified value | Copies `[value, quality, timestamp]` for each tag, like printing the readBlocking result |
| Copy as system.tag.readBlocking(...) | Copies the selected tags' full paths as a ready-to-paste `system.tag.readBlocking([...])` call |
| Go to UDT definition | On a UDT instance, opens its definition in the UDT Definitions tab. On a member of an instance, opens that member inside the definition. Greyed out for tags that aren't part of a UDT instance |
| Go to tag... (`Ctrl+Shift+G`) | Asks for a tag path (prefilled from the clipboard if it holds one), then shows the Tag Browser and selects that tag |

`Ctrl+Shift+G` works anywhere in the Designer.

A **filter box** above the Tag Browser's tabs filters the Tag Browser itself, like the project browser's filter:

- Only matching tags stay in the tree, along with the folders leading to them and everything inside a matching folder. The folders leading to matches expand automatically.
- The tree is still the real Tag Browser, so right-click, editing, drag and drop and the value columns work as usual.
- Matching ignores case and looks anywhere in the path inside the provider. Words separated by spaces must all match: `motor speed` finds `Area1/Motor3/Speed`.
- Wildcards: `*` stands for any characters, `?` for one character. `Area1/*/Speed` and `Pump??/Flow` both work.
- **Paste** filters by the path on the clipboard: the first line, without quotes and without the `[provider]` (or `_types_/`) of a full tag path, so a path from Copy Path or Copy as readBlocking works as-is. **×** clears the filter.
- Enter selects the first match, the down arrow moves into the tree, and Esc clears the filter. Clearing puts back the folders you had expanded before filtering, keeps whatever you selected while filtered, opens its folder and scrolls it to the middle of the view.
- It filters the Tags tree for the provider picked in the Tag Browser, or the UDT Definitions tree while that tab is showing. Switching tab or provider re-applies the filter.
- Each provider's paths are read once (a recursive browse) and cached. The ↻ button re-reads them after you add or rename tags; until then, new tags stay hidden while a filter is on.
- Auto-expand stops after 400 folders, and doesn't happen at all above 1000 matches, because each unopened folder is a browse. The tree is still filtered, so you can open folders yourself.
- Go to tag, and Go to UDT definition, clear the filter if it would hide the tag they're going to.

How it works: the Tag Browser tree has no filter of its own, so while a filter is on, the tree is given a filtering view of its own model (`FilteredTreeModel`). The view returns the real tag nodes and translates the model's events. The value columns, which listen to the tree's model, are moved onto the view for that time. Clearing the filter puts the original model back.

The rest uses the Designer's own tag browser API (`DesignerContext.getTagBrowser()`): `addTagPopupMenuComponent` for the menu, `selectNodeAtPath` to select tags, and the Designer's tag manager to read values and browse paths. The filter box is added by wrapping the Tag Browser's tab panel, and everything is removed again when the module shuts down.

## Script version, for gateways you can't install modules on

[`../jython/designer_tools.py`](../jython/designer_tools.py) has the same features as the module, as a Jython script, and runs on Ignition 8.1 and later. It lasts until the Designer closes, so it has to be run in each Designer session. There are two ways to use it:

1. **Paste and run.** Paste the whole file into **Tools > Script Console** and run it. It installs itself.
2. **Project library.** Add it to the project as a library script named `designer_tools`. After opening the Designer, run `designer_tools.install()` in the Script Console; `designer_tools.uninstall()` removes it. Only the Designer ever runs it, and the gateway and clients just see an unused script. It does add a file to the project, so only do this where that's acceptable.

Running `install()` again replaces the previous copy rather than adding a second one. If this module is installed on the gateway, `install()` does nothing, so the items don't appear twice; `install(force=True)` overrides that.

From the Script Console you can also call `designer_tools.goto_tag("[default]Path/To/Tag")` and `designer_tools.selected_paths()`, or the bare names in paste mode.

## Build

Everything needed is in `.tools/` (gitignored): a portable Temurin JDK 17 and Gradle 8.14. If that folder is missing, unzip a JDK 17 into `.tools/jdk-17...` and Gradle into `.tools/gradle-...`.

```powershell
.\build.ps1
```

Output: `build\Designer-Tools.modl` (signed) or `build\Designer-Tools.unsigned.modl` when signing isn't set up.

Notes for this network:
- `gradle.properties` makes Gradle's Java trust the Windows certificate store, so downloads work through the TLS-inspecting proxy.
- The SDK depends on `jSerialComm`, whose download the proxy blocks (it bundles native DLLs). The module doesn't use it, so both subprojects exclude it.

## Signing

Gateways only accept signed modules, unless they were started with `-Dignition.allowunsignedmodules=true`. `build.ps1` signs with the settings in `gradle-local.properties`:

```properties
ignition.signing.keystoreFile=<path>/signing/keystore.jks
ignition.signing.keystorePassword=...
ignition.signing.certFile=<path>/signing/chain.p7b
ignition.signing.certAlias=designertools
ignition.signing.certPassword=...
```

The certificate in `signing/` is self-signed. When you install the module, the gateway shows the certificate and asks you to trust it once. `signing/` and `gradle-local.properties` are gitignored. To make a new certificate:

```bash
keytool -genkeypair -alias designertools -keyalg RSA -keysize 2048 -validity 3650 \
  -dname "CN=Designer Tools (self-signed dev), O=IGN Snippets" -storetype JKS \
  -keystore signing/keystore.jks -storepass <pw> -keypass <pw>
keytool -exportcert -alias designertools -keystore signing/keystore.jks -storepass <pw> -rfc -file signing/cert.pem
openssl crl2pkcs7 -nocrl -certfile signing/cert.pem -outform DER -out signing/chain.p7b
```

## Install

1. Open the gateway's web page and go to **Platform > Modules > Install or Upgrade a Module** (8.3+/2027).
2. Upload `build\Designer-Tools.modl`, trust the certificate, and accept the license (it's a free module).
3. Reopen the Designer (or open a new one). The module's Designer jar loads at Designer startup.

To update, bump `version` in `build.gradle.kts`, rebuild, and install over the old one.

## Layout

```
module/
├── build.gradle.kts          # io.ia.sdk.modl plugin: module id, name, hooks, scopes
├── settings.gradle.kts       # repositories (Gradle plugin portal + Inductive Automation nexus)
├── gradle.properties         # proxy-friendly TLS settings
├── build.ps1                 # builds with the portable JDK/Gradle in .tools
├── designer/                 # Designer scope (D)
│   └── src/main/java/dev/ignsnippets/designertools/designer/
│       ├── DesignerHook.java     # module entry point in the Designer
│       ├── TagBrowserTools.java  # right-click items (copy value, UDT definition, readBlocking, go to tag)
│       ├── TagSearchPanel.java   # filter box above the tag browser, path index and matching
│       ├── TagTreeFilter.java    # filters one tag tree in place, expands toward matches
│       ├── FilteredTreeModel.java # filtering view of a tree model (same nodes, translated events)
│       └── ValueFormat.java      # tag value -> clipboard text
└── gateway/                  # Gateway scope (G): an empty hook; the gateway just serves the Designer jar
```

New Designer features go in `designer/` and are started from `DesignerHook.startup`.
Other hook points worth knowing: `getModuleMenu()` (menu bar), `getModuleToolbars()` (toolbars), `getFrames()` (dockable panels), and `DesignerContext` (project browser, docking manager, status bar).
