import { Box, Container, Stack, Typography } from '@mui/material';
import { BrandIcon } from './BrandMark';
import Layout from './Layout';
import { ShieldCheckIcon } from './icons';

// Marco de las pantallas de acceso (entrar, registrarse, activar la cuenta): fondo suave de marca
// y la tarjeta centrada. El contenido (campos, etiquetas) lo pone cada página.
export default function AuthFrame({ maxWidth = 440, children }) {
  return (
    <Layout fullBleed>
      <Box sx={{ bgcolor: 'brand.softer', minHeight: '100%', py: { xs: 4, md: 7 } }}>
        <Container sx={{ maxWidth: `${maxWidth + 32}px !important`, px: 2 }}>
          <Stack spacing={2.5} sx={{ alignItems: 'stretch' }}>
            <Box sx={{ display: 'flex', justifyContent: 'center' }}>
              <BrandIcon size={44} />
            </Box>
            {children}
            <Stack direction="row" spacing={1} sx={{ justifyContent: 'center', alignItems: 'center' }}>
              <ShieldCheckIcon sx={{ fontSize: 16, color: 'text.secondary' }} />
              <Typography variant="caption" color="text.secondary">
                Tus datos viajan cifrados y cada institución solo ve lo suyo.
              </Typography>
            </Stack>
          </Stack>
        </Container>
      </Box>
    </Layout>
  );
}
