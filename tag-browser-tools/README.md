# Tag browser tools

Tools for the Designer itself (the Java/Swing side: Tag Browser, menus). The scripts in
`../perspective-tools` only reach the Perspective view editor's web page.

The same tools come three ways; use whichever the gateway allows:

| Version | Where it comes from | Needs | Ignition |
|---|---|---|---|
| **Module** (`module/`) | `Designer-Tools.modl`, installed on the gateway | gateway admin | 8.3+ (built against the 8.3.11 SDK; the APIs it uses are unchanged in 2027.x) |
| **Java agent** (`module/build/Designer-Tools-agent.jar`) | attached to each open Designer by the launcher (`../host`) | a JDK on your PC | 8.3+ |
| **Script** (`jython/designer_tools.py`) | pasted into the Script Console, or a project library | nothing | 8.1+ |

Only one is active in a Designer at a time: the agent stays idle where the module is installed or the script is running, and the script doesn't install where the module or the agent is active.

## What it adds

In the **Tag Browser right-click menu**:

| Item | What it does |
|---|---|
| Copy value > Value | Reads the selected tags and copies their values (what `system.tag.readBlocking(...)[0].value` gives), one per line. Datasets are copied as tab-separated text with a header row, so they paste straight into Excel |
| Copy value > Qualified value | Copies `[value, quality, timestamp]` for each tag, like printing the readBlocking result |
| Copy as system.tag.readBlocking(...) | Copies the selected tags' full paths as a ready-to-paste `system.tag.readBlocking([...])` call |
| Go to UDT definition | On a UDT instance, opens its definition in the UDT Definitions tab. On a member of an instance, opens that member inside the definition. Greyed out for tags that aren't part of a UDT instance |
| Copy UDT path > UDT type | Copies the UDT type of each selected instance, e.g. `Motors/Pump` (the `typeId`, as `system.tag.configure` takes it), one per line. A tag inside an instance copies its instance's type; tags outside UDTs are skipped |
| Copy UDT path > Definition path | The same, as the definition's full path: `[default]_types_/Motors/Pump` |
| Go to parent type | Only on a UDT definition (in the UDT Definitions tab): selects the type it inherits from, shown in the item, e.g. *Go to parent type [Motors/Base]*. If it isn't in the browse info, the parent is read while the menu is open; *No parent type* when there isn't one |
| Go to tag... (`Ctrl+Shift+G`) | Asks for a tag path (prefilled from the clipboard if it holds one), then shows the Tag Browser and selects that tag |

`Ctrl+Shift+G` works anywhere in the Designer.

**Tag paths in the Property Editor** (in `custom`, `params`, and the params passed to embedded views) get a button at the right of the value, like the one Perspective shows for an embedded view's path, but with the Designer's tag icon. Clicking it shows the Tag Browser and selects the tag (clearing the filter if it would hide it).

- It appears when a property's text value is a qualified tag path, `[provider]Folder/Tag` (a space straight after the `]`, as in `[INFO] text`, doesn't count). A plain `Folder/Tag` counts too when the property's name contains `tagPath`; the project's default tag provider is used then.
- It follows the value: it hides when the value stops being a tag path, and appears when it becomes one.
- Only the value itself is looked at: a property bound to a tag shows the tag's value, not its path, so it gets no button. Nor do tag paths inside expressions.
- It doesn't check that the tag exists; if it doesn't, the Tag Browser opens with nothing selected.
- Only these rows get the buttons: the **custom** and **params** sections (a component's or view's custom props, a view's params), and under `props`, an Embedded View's **`props.params`** and a Flex Repeater's **`props.instances`**. The rest of a component's `props` can run to hundreds of rows, all rebuilt every time you select another component, and giving each of them buttons slowed the Designer down; `position` and `meta` don't hold paths.
- Rows of a collapsed branch aren't built until you expand it (that's Ignition's own behaviour), so a collapsed `params` or `instances` costs nothing. Other JSON editors in the Designer are left alone. The module and agent versions have it (8.3+); the script version doesn't yet.

**View paths in those same rows** get Perspective's **go to view** button too, not just an Embedded View's `path`: a view parameter, a custom prop holding a view path (say, for a popup), or a view path passed down in an embedded view's or repeater instance's params. It's Perspective's own button, so it looks and works the same: it shows only when the value is the path of a view in this project (not an inherited one), and clicking it opens the view. Props that already have Perspective's button keep just that one.

A **filter box** above the Tag Browser's tabs filters the Tag Browser itself, like the project browser's filter:

- Only matching tags stay in the tree, along with the folders leading to them and everything inside a matching folder. The folders leading to the shallowest matches (those not inside another matching folder) expand automatically. A match whose own name fits the search is opened one level, so you see its children, collapsed: searching `240098` opens `CLIENT/SITE/CC24/240098` and shows its folders and tags closed, even though everything inside it matches too. `240098/` gives the same view.
- The tree is still the real Tag Browser, so right-click, editing, drag and drop and the value columns work as usual.
- Matching ignores case and looks anywhere in the path inside the provider. Words separated by spaces must all match: `motor speed` finds `Area1/Motor3/Speed`.
- Wildcards: `*` stands for any characters, `?` for one character. `Area1/*/Speed` and `Pump??/Flow` both work.
- **Paste** filters by the path on the clipboard: the first line, without quotes and without the `[provider]` (or `_types_/`) of a full tag path, so a path from Copy Path or Copy as readBlocking works as-is. **×** clears the filter.
- Enter selects the first match, the down arrow moves into the tree, and Esc clears the filter. Clearing puts back the folders you had expanded before filtering, keeps whatever you selected while filtered, opens its folder and scrolls it to the middle of the view.
- It filters the Tags tree for the provider picked in the Tag Browser, or the UDT Definitions tree while that tab is showing. Switching tab or provider re-applies the filter.
- Each provider's paths are read once (a recursive browse) and cached. The ↻ button re-reads them after you add or rename tags; until then, new tags stay hidden while a filter is on.
- Auto-expand stops after 400 folders, and doesn't happen at all above 1000 shallowest matches (matches not inside another matching folder), because each unopened folder is a browse. The tree is still filtered, so you can open folders yourself.
- Go to tag, and Go to UDT definition, clear the filter if it would hide the tag they're going to.

How the Property Editor buttons work: each property row is a `ValueEditor` (`client.jsonedit`), with a panel for helpers such as Perspective's "go to view" button. A Toolkit-wide container listener spots rows as they're built; a row's section comes from its document model's `getScope()` (Perspective's `ComponentPropsDocumentModel`), and only `custom`, `params`, `props.params` and `props.instances` rows get the buttons, added to that panel (the view button is Perspective's `GoToViewPath`, created through the Perspective module's class loader); Perspective empties the panel whenever it sets a row's schema, so the button is added again afterwards. The panel and the row's `DocumentNode` are private and protected fields, read by reflection; on a Designer where they're missing, the button is simply not added.

How the filter works: the Tag Browser tree has no filter of its own, so while a filter is on, the tree is given a filtering view of its own model (`FilteredTreeModel`). The view returns the real tag nodes and translates the model's events. The value columns, which listen to the tree's model, are moved onto the view for that time. Clearing the filter puts the original model back.

The rest uses the Designer's own tag browser API (`DesignerContext.getTagBrowser()`): `addTagPopupMenuComponent` for the menu, `selectNodeAtPath` to select tags, and the Designer's tag manager to read values and browse paths. The filter box is added by wrapping the Tag Browser's tab panel, and everything is removed again when the module shuts down.

## Script version, for gateways you can't install modules on

[`jython/designer_tools.py`](jython/designer_tools.py) has the same features as the module, as a Jython script, and runs on Ignition 8.1 and later. It lasts until the Designer closes, so it has to be run in each Designer session. There are two ways to use it:

1. **Paste and run.** Paste the whole file into **Tools > Script Console** and run it. It installs itself.
2. **Project library.** Add it to the project as a library script named `designer_tools`. After opening the Designer, run `designer_tools.install()` in the Script Console; `designer_tools.uninstall()` removes it. Only the Designer ever runs it, and the gateway and clients just see an unused script. It does add a file to the project, so only do this where that's acceptable.

Running `install()` again replaces the previous copy rather than adding a second one. If this module is installed on the gateway, `install()` does nothing, so the items don't appear twice; `install(force=True)` overrides that.

From the Script Console you can also call `designer_tools.goto_tag("[default]Path/To/Tag")` and `designer_tools.selected_paths()`, or the bare names in paste mode.

## Agent version, loaded into a running Designer

The build also writes `module/build/Designer-Tools-agent.jar`: the same tools as a Java agent. Attaching it to a
running Designer gives you the module's version of the tools on any gateway, with nothing installed on the
gateway and nothing to paste. The launcher (`../host`) attaches it to every open Designer automatically, because
this folder's `component.json` lists it (see *Java agents* in the [main README](../README.md#java-agents)).

- Agent args: the jar's own path, optionally followed by `|force` (install even if the module or script
  version is active) or `|stop` (remove the tools).
- It waits for the Designer to open a project, then installs. It stays idle if the module is installed on
  that gateway, or the script version is active in that Designer.
- Each attach stops the copy already running first, so attaching a rebuilt jar replaces it in place. The
  script version doesn't install while the agent is active.
- The agent's classes are loaded child-first in a class loader on top of the Designer's own, so they see the
  Designer's classes (`agent/Boot.java`, then `designer/AgentEntry.java`).
- Attaching needs a full JDK on the PC (Ignition's bundled runtimes can receive an agent but not attach
  one), and a Designer on Java 17+ (Ignition 8.3 and later). Java 21+ Designers print a one-line "dynamically
  loaded agent" warning to their console.
- Log: `%USERPROFILE%\.ignition\designer-tools-agent.log`.

Attaching by hand, with any JDK's `jcmd` (`jcmd -l` lists Java processes; Designers show as `BootstrapSwing`):

```powershell
jcmd <designer pid> JVMTI.agent_load "<jar>" "<jar>"
```

## Build

Everything needed is in `module/.tools/` (gitignored): a portable Temurin JDK 17 and Gradle 8.14. If that folder is missing, unzip a JDK 17 into `module/.tools/jdk-17...` and Gradle into `module/.tools/gradle-...`.

```powershell
.\module\build.ps1
```

Output in `module\build\`: `Designer-Tools.modl` (signed) or `Designer-Tools.unsigned.modl` when signing isn't set up, and `Designer-Tools-agent.jar`.

Notes for this network:
- `gradle.properties` makes Gradle's Java trust the Windows certificate store, so downloads work through the TLS-inspecting proxy.
- The SDK depends on `jSerialComm`, whose download the proxy blocks (it bundles native DLLs). The module doesn't use it, so both subprojects exclude it.

## Signing

Gateways only accept signed modules, unless they were started with `-Dignition.allowunsignedmodules=true`. `build.ps1` signs with the settings in `module/gradle-local.properties` (absolute paths, so update them if you move the folder):

```properties
ignition.signing.keystoreFile=<path>/signing/keystore.jks
ignition.signing.keystorePassword=...
ignition.signing.certFile=<path>/signing/chain.p7b
ignition.signing.certAlias=designertools
ignition.signing.certPassword=...
```

The certificate in `module/signing/` is self-signed. When you install the module, the gateway shows the certificate and asks you to trust it once. `signing/` and `gradle-local.properties` are gitignored. To make a new certificate:

```bash
keytool -genkeypair -alias designertools -keyalg RSA -keysize 2048 -validity 3650 \
  -dname "CN=Designer Tools (self-signed dev), O=IGN Snippets" -storetype JKS \
  -keystore signing/keystore.jks -storepass <pw> -keypass <pw>
keytool -exportcert -alias designertools -keystore signing/keystore.jks -storepass <pw> -rfc -file signing/cert.pem
openssl crl2pkcs7 -nocrl -certfile signing/cert.pem -outform DER -out signing/chain.p7b
```

## Install

1. Open the gateway's web page and go to **Platform > Modules > Install or Upgrade a Module** (8.3+/2027).
2. Upload `module\build\Designer-Tools.modl`, trust the certificate, and accept the license (it's a free module).
3. Reopen the Designer (or open a new one). The module's Designer jar loads at Designer startup.

To update, bump `version` in `build.gradle.kts`, rebuild, and install over the old one.

## Layout

```
tag-browser-tools/
├── component.json                # tells the launcher to attach module/build/Designer-Tools-agent.jar
├── jython/
│   └── designer_tools.py         # script version (8.1+)
└── module/
    ├── build.gradle.kts          # io.ia.sdk.modl plugin: module id, name, hooks, scopes
    ├── settings.gradle.kts       # repositories (Gradle plugin portal + Inductive Automation nexus)
    ├── gradle.properties         # proxy-friendly TLS settings
    ├── build.ps1                 # builds with the portable JDK/Gradle in .tools
    ├── designer/                 # Designer scope (D); also packed as build/Designer-Tools-agent.jar
    │   ├── src/main/java/dev/ignsnippets/designertools/agent/
    │   │   └── Boot.java             # Java agent entry: finds the Designer's class loader, loads the tools on top
    │   └── src/main/java/dev/ignsnippets/designertools/designer/
    │       ├── DesignerHook.java     # module entry point in the Designer
    │       ├── AgentEntry.java       # start-up when loaded as a Java agent instead of as a module
    │       ├── TagBrowserTools.java  # right-click items (copy value, UDT definition, readBlocking, go to tag)
    │       ├── TagSearchPanel.java   # filter box above the tag browser, path index and matching
    │       ├── PropertyLinks.java    # Property Editor buttons: show a tag path in the Tag Browser, open a view path
    │       ├── TagTreeFilter.java    # filters one tag tree in place, expands toward matches
    │       ├── FilteredTreeModel.java # filtering view of a tree model (same nodes, translated events)
    │       └── ValueFormat.java      # tag value -> clipboard text
    └── gateway/                  # Gateway scope (G): an empty hook; the gateway just serves the Designer jar
```

New Designer features go in `module/designer/` and are started from `TagBrowserTools.install` (both the module's `DesignerHook` and the agent's `AgentEntry` call it).
Other hook points worth knowing: `getModuleMenu()` (menu bar), `getModuleToolbars()` (toolbars), `getFrames()` (dockable panels), and `DesignerContext` (project browser, docking manager, status bar).
