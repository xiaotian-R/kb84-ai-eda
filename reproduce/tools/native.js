// The Python runner supplies opts with the project document IDs, operation and output directory.
const deadline = Date.now() + 30000;
let pages;
do {
    pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
    if (Array.isArray(pages) && pages.some(p => p.uuid === opts.sheet)) break;
    await new Promise(resolve => setTimeout(resolve, 400));
} while (Date.now() < deadline);
if (!pages?.some(p => p.uuid === opts.sheet)) throw new Error("Project pages unavailable");
async function openDoc(id) {
    const tab = await eda.dmt_EditorControl.openDocument(id);
    if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab, 30000))
        throw new Error("Document did not open " + id);
}
async function openPcb() {
    await openDoc(opts.pcb);
    if ((await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid !== opts.pcb) throw new Error("Wrong PCB");
}
if (opts.mode === "repour") {
    await openPcb();
    const requested = await eda.pcb_PrimitivePour.getAll();
    if (requested.length < 2) throw new Error("Expected at least two planes");
    const rebuilt = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
    if (!Array.isArray(rebuilt) || rebuilt.length < 2) throw new Error("Pour rebuild incomplete");
    if (!await eda.pcb_Document.save()) throw new Error("PCB save failed");
    return {rebuilt: rebuilt.length};
}
if (opts.mode === "capture") {
    await openDoc(opts.sheet);
    if ((await eda.dmt_Schematic.getCurrentSchematicPageInfo())?.uuid !== opts.sheet)
        throw new Error("Wrong schematic page");
    const schematic = JSON.parse(await eda.sch_Netlist.getNetlist("JLCEDA"));
    const schDrc = await eda.sch_Drc.check(true, false, true);
    await openPcb();
    const pcb = JSON.parse(await eda.pcb_Net.getNetlist("JLCEDA"));
    const pcbDrc = await eda.pcb_Drc.check(true, false, true);
    const pcbDrcPassed = await eda.pcb_Drc.check(true, false, false);
    if (!Array.isArray(schDrc) || !Array.isArray(pcbDrc)) throw new Error("Missing DRC arrays");
    const ratlines = [];
    const seen = new Set();
    let cursor;
    do {
        const page = await eda.pcb_Document.getRatlines({cursor, limit: 200});
        if (!Array.isArray(page.items)) throw new Error("Invalid ratlines");
        ratlines.push(...page.items);
        cursor = page.hasMore ? page.nextCursor : undefined;
        if (page.hasMore && (!cursor || seen.has(cursor))) throw new Error("Invalid ratline cursor");
        seen.add(cursor);
        if (!page.hasMore && page.total !== ratlines.length) throw new Error("Ratline total mismatch");
    } while (cursor);
    const layers = await eda.pcb_Layer.getTheNumberOfCopperLayers();
    const result = {pages: pages.map(p => ({name:p.name,uuid:p.uuid})), schematic, pcb, schDrc, pcbDrc, pcbDrcPassed, ratlines, layers};
    return JSON.stringify(result).replace(/[^\x00-\x7F]/g, c => "\\u" + c.charCodeAt(0).toString(16).padStart(4,"0"));
}
if (opts.mode !== "export") throw new Error("Unknown operation");
await openPcb();
const result = [];
for (const kind of ["bom","cpl","gerber"]) {
    let file, name;
    if (kind === "bom") {
        name = "KB84_V1_5_BOM.csv";
        file = await eda.pcb_ManufactureData.getBomFile("KB84_V1_5_BOM","csv");
    } else if (kind === "cpl") {
        name = "KB84_V1_5_CPL.csv";
        file = await eda.pcb_ManufactureData.getPickAndPlaceFile("KB84_V1_5_CPL","csv","mm");
    } else {
        name = "KB84_PCB_V1_5_Gerber.zip";
        file = await eda.pcb_ManufactureData.getGerberFile("KB84_PCB_V1_5_Gerber");
    }
    if (!file?.size || !await eda.sys_FileSystem.saveFileToFileSystem(opts.out+"/"+name,file))
        throw new Error("Native export failed: "+kind);
    result.push({name,bytes:file.size});
}
return result;
