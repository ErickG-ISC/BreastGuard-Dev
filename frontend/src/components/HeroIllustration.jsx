import { Box } from '@mui/material';

// Ilustración de la portada (SVG propio, sin imágenes de stock ni datos reales): un sector de
// ecografía sobre fondo oscuro, con la zona observada por el modelo delineada, y una tarjeta de
// reporte. Colores tomados de las variables CSS del tema.
export default function HeroIllustration() {
  const v = (name) => `var(--mui-palette-${name})`;
  return (
    <Box
      component="svg"
      viewBox="0 0 440 340"
      role="img"
      aria-label="Ilustración: ecografía con la zona observada por el modelo y un reporte para la médica"
      sx={{ width: '100%', height: 'auto', display: 'block' }}
    >
      <defs>
        <clipPath id="sector">
          <path d="M150 34 L290 34 L388 268 Q220 318 52 268 Z" />
        </clipPath>
        <pattern id="speckle" width="6" height="6" patternUnits="userSpaceOnUse">
          <circle cx="1.5" cy="1.5" r="0.7" fill="#ffffff" opacity="0.16" />
          <circle cx="4.5" cy="4" r="0.5" fill="#ffffff" opacity="0.1" />
        </pattern>
      </defs>

      {/* Visor */}
      <rect x="20" y="14" width="400" height="296" rx="18" fill={v('imaging-main')} />
      <g clipPath="url(#sector)">
        <rect x="40" y="30" width="360" height="290" fill="#1b1f27" />
        <rect x="40" y="30" width="360" height="290" fill="url(#speckle)" />
        {/* Capas de tejido */}
        <path d="M40 92 Q220 70 400 96" stroke="#ffffff" strokeOpacity="0.22" strokeWidth="6" fill="none" />
        <path d="M40 132 Q220 118 400 140" stroke="#ffffff" strokeOpacity="0.12" strokeWidth="10" fill="none" />
        <path d="M40 222 Q220 236 400 214" stroke="#ffffff" strokeOpacity="0.14" strokeWidth="8" fill="none" />
        {/* Lesión hipoecoica */}
        <ellipse cx="230" cy="176" rx="38" ry="24" fill="#0b0d11" opacity="0.85" />
        {/* Zona observada por el modelo */}
        <ellipse cx="230" cy="176" rx="58" ry="40" fill={v('primary-main')} opacity="0.22" />
        <ellipse
          cx="230"
          cy="176"
          rx="58"
          ry="40"
          fill="none"
          stroke={v('primary-light')}
          strokeWidth="2"
          strokeDasharray="6 5"
        />
      </g>
      {/* Escala lateral del ecógrafo */}
      {[60, 100, 140, 180, 220, 260].map((y) => (
        <line key={y} x1="400" x2="408" y1={y} y2={y} stroke="#ffffff" strokeOpacity="0.4" strokeWidth="1.5" />
      ))}

      {/* Tarjeta de reporte */}
      <g transform="translate(250 222)">
        <rect width="178" height="104" rx="12" fill={v('background-paper')} stroke={v('divider')} />
        <rect x="16" y="16" width="64" height="18" rx="5" fill={v('brand-soft')} />
        <text x="24" y="29" fontSize="10.5" fontWeight="700" fill={v('primary-dark')} fontFamily="inherit">
          Revisar
        </text>
        <rect x="16" y="46" width="132" height="8" rx="4" fill={v('text-primary')} opacity="0.75" />
        <rect x="16" y="62" width="146" height="6" rx="3" fill={v('text-secondary')} opacity="0.35" />
        <rect x="16" y="74" width="118" height="6" rx="3" fill={v('text-secondary')} opacity="0.35" />
        <circle cx="152" cy="25" r="9" fill={v('secondary-main')} />
        <path d="M148 25 l3 3 l5 -6" stroke="#ffffff" strokeWidth="2" fill="none" strokeLinecap="round" />
      </g>
    </Box>
  );
}
