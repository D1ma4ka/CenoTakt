/// <reference types="vite/client" />
import { prepareZXingModule, readBarcodes } from "zxing-wasm/reader";
import wasm from "zxing-wasm/reader/zxing_reader.wasm?url";
prepareZXingModule({ overrides: { locateFile: () => wasm } });

export async function decode(source: ImageData | File) {
  const results = await readBarcodes(source, {
    formats: ["DataMatrix"],
    textMode: "Plain",
    maxNumberOfSymbols: 2,
  });
  if (results.length > 1)
    throw Error("В кадре несколько кодов. Оставьте одну упаковку.");
  return results[0]?.text;
}
