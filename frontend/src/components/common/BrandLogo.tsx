interface BrandLogoProps {
  size?: number;
}

export function BrandLogo({ size = 24 }: BrandLogoProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 46 46"
      fill="none"
      stroke="currentColor"
      strokeWidth="3"
      strokeLinecap="butt"
      aria-hidden="true"
      className="brand-svg-logo"
    >
      <g>
        <path d="M23 0V19.5" />
        <path d="M14 10.2L23 19.2L32 10.2" />
      </g>
      <g transform="rotate(90 23 23)">
        <path d="M23 0V19.5" />
        <path d="M14 10.2L23 19.2L32 10.2" />
      </g>
      <g transform="rotate(180 23 23)">
        <path d="M23 0V19.5" />
        <path d="M14 10.2L23 19.2L32 10.2" />
      </g>
      <g transform="rotate(270 23 23)">
        <path d="M23 0V19.5" />
        <path d="M14 10.2L23 19.2L32 10.2" />
      </g>
    </svg>
  );
}
