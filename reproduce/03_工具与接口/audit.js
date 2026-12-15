// Invoked by check_project.py with IDs read from the copied .eprj3 manifest.
const requireAudit = (ok, message) => { if (!ok) throw new Error(message); };
const deadline = Date.now() + 45000;
let pages;
do {
    pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
    if (Array.isArray(pages) && pages.length === options.sheets.length &&
        options.sheets.every(id => pages.some(sheet => sheet.uuid === id))) break;
    requireAudit(Date.now() < deadline, "Schematic inventory did not match the project");
    await new Promise(resolve => setTimeout(resolve, 400));
} while (true);

async function openDocument(id, board) {
    const tab = await eda.dmt_EditorControl.openDocument(id);
    requireAudit(tab && await eda.dmt_EditorControl.waitForDocumentReady(tab, 45000),
                 "Document not ready");
    const current = board ? await eda.dmt_Pcb.getCurrentPcbInfo()
                          : await eda.dmt_Schematic.getCurrentSchematicPageInfo();
    requireAudit(current?.uuid === id, "Unexpected active document");
}

if (options.repour) {
    await openDocument(options.pcb, true);
    const outlines = await eda.pcb_PrimitivePour.getAll();
    requireAudit(Array.isArray(outlines) && outlines.length > 0, "No pour outlines available");
    const result = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
    requireAudit(Array.isArray(result) && result.length > 0, "Missing copper rebuild result");
    requireAudit(await eda.pcb_Document.save() === true, "PCB save was not confirmed");
    return {requested: outlines.length, rebuilt: result.length, saved: true};
}

async function drc(api) {
    const issues = await api.check(true, false, true);
    const passed = await api.check(true, false, false);
    requireAudit(Array.isArray(issues) && typeof passed === "boolean", "Unknown DRC response");
    return {issues, passed};
}

async function readRatlines() {
    const all = [];
    const seen = new Set();
    let cursor, total;
    do {
        const page = await eda.pcb_Document.getRatlines({cursor, limit: 200});
        requireAudit(Array.isArray(page?.items) && typeof page.hasMore === "boolean" &&
                     Number.isSafeInteger(page.total) && page.total >= 0, "Unknown ratline response");
        if (total === undefined) total = page.total;
        all.push(...page.items);
        requireAudit(page.total === total && all.length <= total, "Ratline count changed");
        if (!page.hasMore) break;
        cursor = page.nextCursor;
        requireAudit(page.items.length > 0 && cursor != null && cursor !== "" && !seen.has(cursor),
                     "Missing or repeated cursor");
        seen.add(cursor);
    } while (true);
    requireAudit(all.length === total, "Incomplete ratline list");
    return all;
}

await openDocument(options.sheets[0], false);
const schematic = JSON.parse(await eda.sch_Netlist.getNetlist("JLCEDA"));
const schDrc = await drc(eda.sch_Drc);
await openDocument(options.pcb, true);
const pcb = JSON.parse(await eda.pcb_Net.getNetlist("JLCEDA"));
const pcbDrc = await drc(eda.pcb_Drc);
const copperLayers = await eda.pcb_Layer.getTheNumberOfCopperLayers();
requireAudit(Number.isSafeInteger(copperLayers) && copperLayers > 0, "Unknown copper layer count");
const ratlines = await readRatlines();
const report = {sheets: pages.length, copperLayers, schematic, pcb, schDrc, pcbDrc, ratlines};
// Preserve non-ASCII names even through CLI versions using a legacy console code page.
return JSON.stringify(report).replace(/[^\x00-\x7f]/g, c =>
    "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
