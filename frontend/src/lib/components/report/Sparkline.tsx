/** Minimal score-over-time line. Pure SVG; no chart dependency. */
export default function Sparkline({ values, width = 220, height = 56 }: { values: number[]; width?: number; height?: number }) {
  if (values.length < 2) return null;
  const pad = 6;
  const min = Math.min(...values, 0);
  const max = Math.max(...values, 100);
  const x = (i: number) => pad + (i * (width - pad * 2)) / (values.length - 1);
  const y = (v: number) => height - pad - ((v - min) / (max - min || 1)) * (height - pad * 2);
  const d = values.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const last = values.length - 1;
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`Score history: ${values.join(', ')}`}>
      <path d={d} fill="none" stroke="var(--gs-accent)" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
      {values.map((v, i) => (
        <circle key={i} cx={x(i)} cy={y(v)} r={i === last ? 3.5 : 2.5} fill={i === last ? 'var(--gs-accent)' : 'var(--gs-surface)'} stroke="var(--gs-accent)" strokeWidth={1.5} />
      ))}
    </svg>
  );
}
