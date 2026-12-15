// Runs inside a newly opened headless editor. No existing project is used as a template.
const {create, expected} = __CLI__.args;
const check = (condition, message) => { if (!condition) throw Error(message); };
// A local folder may expose its pages before waitForReady reports success.
const deadline = Date.now() + 60000;
let boards;
do {
    // The client provisions a default board asynchronously for an empty local index.
    // Calling createBoard() in the meantime can produce an unwanted second board.
    boards = await eda.dmt_Board.getAllBoardsInfo();
    if (Array.isArray(boards) && boards[0]?.pcb?.uuid && boards[0]?.schematic?.page?.length &&
        (!expected || boards[0].pcb.uuid === expected.pcb)) break;
    check(Date.now() < deadline, "No matching project documents");
    await new Promise(resolve => setTimeout(resolve, 350));
} while (true);
check(boards.length === 1, "Expected one new board");
const {schematic, pcb} = boards[0];
const ids = {sheets: schematic.page.map(p => p.uuid), pcb: pcb.uuid};
check(ids.sheets.length && ids.sheets.every(Boolean) && ids.pcb, "Missing document IDs");
if (expected) {
    check(expected.pcb === ids.pcb && expected.sheets.length === ids.sheets.length &&
        expected.sheets.every(id => ids.sheets.includes(id)), "Wrong PCB or sheets after reopening");
}
for (const id of [...ids.sheets, ids.pcb]) {
    const tab = await eda.dmt_EditorControl.openDocument(id);
    check(tab && await eda.dmt_EditorControl.waitForDocumentReady(tab, 45000), "Document not ready");
    const layout = id === ids.pcb;
    const active = layout ? await eda.dmt_Pcb.getCurrentPcbInfo()
                          : await eda.dmt_Schematic.getCurrentSchematicPageInfo();
    check(active?.uuid === id, "Wrong document");
    if (create) {
        const ok = layout ? await eda.pcb_Document.save() : await eda.sch_Document.save();
        check(ok, "Save failed");
    }
}
return ids;
