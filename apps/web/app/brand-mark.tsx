import { cn } from "@/lib/utils";

export default function BrandMark({ size = 32, className }: { size?: number; className?: string }) {
  return (
    <svg
      className={cn("brand-mark-svg", className)}
      width={size}
      height={size}
      viewBox="0 0 36 36"
      fill="none"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="brand-bg" x1="4" y1="2" x2="32" y2="34" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#2c6954" />
          <stop offset="100%" stopColor="#1b4335" />
        </linearGradient>
        <linearGradient id="brand-star" x1="18" y1="11" x2="18" y2="29" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#f7fca8" />
          <stop offset="100%" stopColor="#dce85f" />
        </linearGradient>
      </defs>
      <rect x="1" y="1" width="34" height="34" rx="9" fill="url(#brand-bg)" />
      <rect x="1.5" y="1.5" width="33" height="33" rx="8.5" stroke="#ffffff" strokeOpacity="0.14" />
      <rect x="10.5" y="6" width="2.8" height="5" rx="1.4" fill="#e6f2e8" />
      <rect x="22.7" y="6" width="2.8" height="5" rx="1.4" fill="#e6f2e8" />
      <rect x="7" y="10.5" width="22" height="1.5" rx="0.75" fill="#e6f2e8" fillOpacity="0.32" />
      <path
        d="M18 13.5C18.55 17.6 19.9 19.05 24 19.6C19.9 20.15 18.55 21.6 18 25.7C17.45 21.6 16.1 20.15 12 19.6C16.1 19.05 17.45 17.6 18 13.5Z"
        fill="url(#brand-star)"
      />
      <circle cx="25.8" cy="25.6" r="1.5" fill="#eef6ea" fillOpacity="0.88" />
    </svg>
  );
}
