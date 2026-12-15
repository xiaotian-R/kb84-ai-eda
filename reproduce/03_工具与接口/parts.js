// Resolve library bindings only. Purchasing and allocation are separate checks.
const requests = __CLI__.args.items;
const matches = await eda.lib_Device.getByLcscIds(requests.map(p => p.code));
if (!Array.isArray(matches)) throw Error("Library lookup unavailable");
const results = [];
for (const {code, model} of requests) {
    const exact = matches.filter(d => d.otherProperty?.["Supplier Part"] === code &&
        d.otherProperty?.["Manufacturer Part"] === model);
    if (exact.length !== 1) throw Error(code + " model mismatch or ambiguous library result");
    const d = exact[0];
    if (!d.uuid || !d.libraryUuid || !d.symbolUuid || !d.footprintUuid)
        throw Error(code + " incomplete device binding");
    const symbol = await eda.lib_Symbol.getDocumentSource(d.symbolUuid, d.libraryUuid);
    const footprint = await eda.lib_Footprint.getDocumentSource(d.footprintUuid, d.libraryUuid);
    if (!symbol?.trim() || !footprint?.trim()) throw Error(code + " missing library source");
    results.push({code, model, uuid:d.uuid, libraryUuid:d.libraryUuid, symbolUuid:d.symbolUuid,
        footprintUuid:d.footprintUuid, footprint:d.footprintName,
        symbolChars:symbol.length, footprintChars:footprint.length});
}
return results;
