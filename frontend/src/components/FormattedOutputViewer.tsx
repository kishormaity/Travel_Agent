import React from "react"
export function RenderFormattedBlocks({ content }: { content: string }) {
  if (!content) return null;

  const lines = content.split("\n");
  const blocks: React.ReactNode[] = [];
  let tableBuffer: string[] = [];
  let listBuffer: string[] = [];
  let blockIndex = 0;

  const flushTable = () => {
    if (tableBuffer.length === 0) return;
    const currentTable = [...tableBuffer];
    tableBuffer = [];

    // Parse header, separator, rows
    const headerLine = currentTable[0];
    const dataLines = currentTable.slice(1).filter((l) => !l.includes("---"));

    const parseRow = (line: string) =>
      line
        .split("|")
        .slice(1, -1)
        .map((cell) => cell.trim());

    const headers = parseRow(headerLine);
    const rows = dataLines.map(parseRow);

    blocks.push(
      <div key={`table-${blockIndex++}`} className="my-4 overflow-x-auto rounded-xl border border-stone-200/90 shadow-2xs">
        <table className="w-full text-left text-xs sm:text-sm border-collapse">
          <thead className="bg-[#1B4332] text-white">
            <tr>
              {headers.map((h, i) => (
                <th key={i} className="px-4 py-3 font-semibold tracking-wide border-b border-[#2D6A4F]">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-stone-200 bg-white">
            {rows.map((row, rIdx) => (
              <tr key={rIdx} className={rIdx % 2 === 0 ? "bg-white hover:bg-stone-50/60" : "bg-stone-50/40 hover:bg-stone-50"}>
                {row.map((cell, cIdx) => (
                  <td key={cIdx} className="px-4 py-3 text-stone-700 font-normal">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  };

  const flushList = () => {
    if (listBuffer.length === 0) return;
    const currentList = [...listBuffer];
    listBuffer = [];

    blocks.push(
      <ul key={`list-${blockIndex++}`} className="my-3 space-y-2 text-xs sm:text-sm text-stone-700 pl-4 list-disc marker:text-[#1B4332]">
        {currentList.map((item, idx) => (
          <li key={idx} className="leading-relaxed">
            {item}
          </li>
        ))}
      </ul>
    );
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trim();

    // Table line
    if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
      flushList();
      tableBuffer.push(trimmed);
      continue;
    } else {
      flushTable();
    }

    // Bullet list line
    if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
      listBuffer.push(trimmed.slice(2).trim());
      continue;
    } else {
      flushList();
    }

    // Empty line
    if (!trimmed) {
      continue;
    }

    // Day Heading detection (e.g., "Day 1 - 10 Jan" or "Day 1:")
    if (/^Day\s+\d+/i.test(trimmed)) {
      blocks.push(
        <div key={`day-hdr-${blockIndex++}`} className="mt-5 mb-2 pt-3 border-t border-stone-200/80 first:border-0 first:mt-0">
          <span className="inline-flex items-center px-2.5 py-1 rounded-lg text-xs font-bold bg-[#1B4332] text-white">
            {trimmed}
          </span>
        </div>
      );
      continue;
    }

    // Regular paragraph
    blocks.push(
      <p key={`p-${blockIndex++}`} className="my-2.5 text-xs sm:text-sm text-stone-700 leading-relaxed font-normal">
        {trimmed}
      </p>
    );
  }

  flushTable();
  flushList();

  return <div className="space-y-1">{blocks}</div>;
}
