// export_board.py provides the checked project IDs and a new temporary output folder.
const deadline = Date.now() + 45000;
while (true) {
    const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
    if (Array.isArray(pages) && pages.length === options.sheets.length &&
        options.sheets.every(id => pages.some(p => p.uuid === id))) break;
    if (Date.now() >= deadline) throw new Error("Unexpected project sheets");
    await new Promise(resolve => setTimeout(resolve, 400));
}
const tab = await eda.dmt_EditorControl.openDocument(options.pcb);
if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab, 45000) ||
    (await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid !== options.pcb)
    throw new Error("Unexpected PCB document");

const sizes = {};
async function write(name, file) {
    if (!file?.size || !await eda.sys_FileSystem.saveFileToFileSystem(options.out + "/" + name, file))
        throw new Error("Native export failed: " + name);
    sizes[name] = file.size;
}
const api = eda.pcb_ManufactureData;
await write("BOM.csv", await api.getBomFile("BOM", "csv"));
await write("CPL.csv", await api.getPickAndPlaceFile("CPL", "csv", "mm"));
await write("Gerber.zip", await api.getGerberFile("Gerber"));
return sizes;
