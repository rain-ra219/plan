export type ChunkSettings = {
  chunk_strategy: "fixed_size" | "structure_aware";
  chunk_size: number;
  chunk_overlap: number;
};


export function KnowledgeChunkSettings({
  value,
  onChange,
  disabled = false
}: {
  value: ChunkSettings;
  onChange: (value: ChunkSettings) => void;
  disabled?: boolean;
}) {
  return (
    <div className="chunk-settings">
      <label>
        <span>切块方式</span>
        <select
          value={value.chunk_strategy}
          disabled={disabled}
          onChange={(event) => onChange({ ...value, chunk_strategy: event.target.value as ChunkSettings["chunk_strategy"] })}
        >
          <option value="fixed_size">固定长度</option>
          <option value="structure_aware">按段落结构</option>
        </select>
      </label>
      <label>
        <span>切块长度</span>
        <input
          type="number"
          min={100}
          max={4000}
          value={value.chunk_size}
          disabled={disabled}
          onChange={(event) => onChange({ ...value, chunk_size: Number(event.target.value) })}
        />
      </label>
      <label>
        <span>重叠长度</span>
        <input
          type="number"
          min={0}
          max={Math.max(value.chunk_size - 1, 0)}
          value={value.chunk_overlap}
          disabled={disabled}
          onChange={(event) => onChange({ ...value, chunk_overlap: Number(event.target.value) })}
        />
      </label>
    </div>
  );
}
