import { Box, Typography } from '@mui/material';
import { Link as RouterLink } from 'react-router-dom';

// Escudo con el lazo de la causa. Los colores salen de las variables CSS del tema (claro/oscuro)
export function BrandIcon({ size = 32, title }) {
  return (
    <Box
      component="svg"
      viewBox="0 0 32 32"
      width={size}
      height={size}
      role={title ? 'img' : undefined}
      aria-hidden={title ? undefined : true}
      aria-label={title}
      sx={{ flexShrink: 0, display: 'block' }}
    >
      <path
        d="M16 1.8 27.6 6.2v8.6c0 7.6-5 12.8-11.6 15.4C9.4 27.6 4.4 22.4 4.4 14.8V6.2Z"
        fill="var(--mui-palette-primary-main)"
      />
      <path
        d="M16 9.2c-2.5 0-3.8 2-3.1 4.1l5.9 9.6M16 9.2c2.5 0 3.8 2 3.1 4.1l-5.9 9.6"
        fill="none"
        stroke="var(--mui-palette-primary-contrastText)"
        strokeWidth="2.3"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Box>
  );
}

// Marca completa: escudo + "Breast" en magenta y "Guard" en marino
export default function BrandMark({ size = 30, caption, to = '/' }) {
  const content = (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.25, minWidth: 0 }}>
      <BrandIcon size={size} />
      <Box sx={{ minWidth: 0 }}>
        <Typography
          component="span"
          sx={{ display: 'block', fontWeight: 700, fontSize: size * 0.68, lineHeight: 1.1, letterSpacing: '-0.01em' }}
        >
          <Box component="span" sx={{ color: 'primary.main' }}>
            Breast
          </Box>
          <Box component="span" sx={{ color: 'brand.ink' }}>
            Guard
          </Box>
        </Typography>
        {caption && (
          <Typography component="span" variant="caption" sx={{ display: 'block', lineHeight: 1.3, color: 'text.secondary' }}>
            {caption}
          </Typography>
        )}
      </Box>
    </Box>
  );
  if (!to) return content;
  return (
    <Box component={RouterLink} to={to} aria-label="BreastGuard, inicio" sx={{ textDecoration: 'none', display: 'inline-flex', minWidth: 0 }}>
      {content}
    </Box>
  );
}
