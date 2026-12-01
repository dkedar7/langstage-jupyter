/**
 * What the chat tells the agent about the notebook cell the cursor is in (gh #217).
 *
 * Sent with every message while a notebook is focused, whether or not any text
 * is selected, so "why did this cell fail?" doesn't make the agent count cells.
 */
export interface ActiveCellInfo {
  index: number;
  cell_type: string;
  execution_count: number | null;
  has_error: boolean;
}

/** Summarise a cell from its nbformat JSON (``ICellModel.toJSON()``). */
export function describeActiveCell(
  index: number,
  cell: {
    cell_type?: string;
    execution_count?: number | null;
    outputs?: unknown;
  },
): ActiveCellInfo {
  const outputs = Array.isArray(cell.outputs) ? cell.outputs : [];
  return {
    index,
    cell_type: cell.cell_type || "code",
    execution_count:
      typeof cell.execution_count === "number" ? cell.execution_count : null,
    has_error: outputs.some(
      (o: any) => o && typeof o === "object" && o.output_type === "error",
    ),
  };
}
