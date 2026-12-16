import Link from 'next/link';

export default function NotFound() {
  return (
    <div className="mx-auto max-w-xl px-5 py-16 text-center">
      <h1 className="text-2xl font-black uppercase tracking-tight mb-3" style={{ fontFamily: 'var(--font-titillium)' }}>
        Page not found
      </h1>
      <p className="text-sm text-[#b4b4c8] mb-6">There is no page at this address.</p>
      <Link href="/" className="rounded-md bg-[#e10600] px-5 py-2.5 text-sm font-semibold text-white">Back to the dashboard</Link>
    </div>
  );
}
