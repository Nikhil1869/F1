'use client';

import { motion } from 'framer-motion';

export default function MetricCard({ label, value, suffix = '', small = false }) {
  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.9 }}
      animate={{ opacity: 1, scale: 1 }}
      transition={{ duration: 0.4 }}
      className="glass h-full rounded-[14px] p-6 relative overflow-hidden"
    >
      <div aria-hidden="true" className="absolute top-0 left-6 w-10 h-[3px] bg-[#ff5948]" />
      <div className="text-[0.65rem] font-bold text-[#8c8ca3] uppercase tracking-[2px] mb-2">
        {label}
      </div>
      <div className={`font-black ${small ? 'text-xl font-semibold text-[#f0f0f5]' : 'text-[2.1rem] text-[#f0f0f5]'}`}>
        {typeof value === 'number' && suffix === '%' ? value.toFixed(1) : value}{suffix}
      </div>
    </motion.div>
  );
}
