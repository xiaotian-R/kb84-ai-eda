// Read from the active editor's native JLCEDA netlist, never from the design CSV.
const {sheets, pcb, layout} = __CLI__.args;
const id = layout ? pcb : sheets[0];
const readyBy = Date.now() + 45000;
for (;;) {
    const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
    if (Array.isArray(pages) && pages.length === sheets.length &&
            sheets.every(key => pages.some(p => p.uuid === key))) break;
    if (Date.now() > readyBy) throw Error("Schematic pages not ready");
    await new Promise(resolve => setTimeout(resolve, 350));
}
const tab = await eda.dmt_EditorControl.openDocument(id);
if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab, 45000)) throw Error("Open failed");
const active = layout ? await eda.dmt_Pcb.getCurrentPcbInfo()
                      : await eda.dmt_Schematic.getCurrentSchematicPageInfo();
if (active?.uuid !== id) throw Error("Wrong active document");
const text = layout ? await eda.pcb_Net.getNetlist("JLCEDA") : await eda.sch_Netlist.getNetlist("JLCEDA");
const {components} = JSON.parse(text);
const rows = [];
for (const c of Object.values(components)) {
    const ref = c.props.Designator;
    if (!ref) throw Error("Missing designator");
    const numbered = Object.entries(c.pinInfoMap).filter(([pin]) => pin);
    if (!numbered.length) throw Error("No physical pin numbers on " + ref);
    for (const [pin, data] of numbered) {
        if (typeof data.net !== "string" || data.net.trim().toUpperCase() === "NC")
            throw Error("Missing or ambiguous network on " + ref + "." + pin);
        rows.push([ref, pin, data.net || "NC"]);
    }
}
if (!rows.length) throw Error("Empty netlist");
return rows;
