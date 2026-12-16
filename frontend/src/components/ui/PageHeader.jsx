export default function PageHeader({ title, gradient, subtitle }) {
  return (
    <header className="analysis-header">
      <h1>{title} {gradient}</h1>
      {subtitle && <p>{subtitle}</p>}
    </header>
  );
}
