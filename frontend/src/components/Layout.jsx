import { AppBar, Box, Button, Container, Link, Stack, Toolbar, Typography } from '@mui/material';
import { Link as RouterLink, useLocation } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { homeFor } from '../auth/roles';
import BrandMark from './BrandMark';
import { InfoIcon } from './icons';

export const DISCLAIMER =
  'Herramienta de apoyo al diagnóstico. No sustituye el criterio ni la consulta médica.';

// Aviso permanente con diseño propio (no letra pequeña perdida al final)
export function DisclaimerNote({ withModelLink = true }) {
  return (
    <Box
      role="note"
      sx={{
        display: 'flex',
        gap: 1.5,
        alignItems: 'flex-start',
        p: 2,
        borderRadius: 2,
        bgcolor: 'brand.softer',
        border: 1,
        borderColor: 'divider',
      }}
    >
      <InfoIcon fontSize="small" sx={{ color: 'primary.main', mt: '2px' }} />
      <Typography variant="body2" color="text.secondary">
        {DISCLAIMER}
        {withModelLink && (
          <>
            {' '}
            <Link component={RouterLink} to="/acerca-del-modelo">
              Acerca del modelo
            </Link>
          </>
        )}
      </Typography>
    </Box>
  );
}

function HeaderActions() {
  const { user, logout } = useAuth();
  const { pathname } = useLocation();
  if (user) {
    return (
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
        <Button component={RouterLink} to={homeFor(user.role)} variant="outlined" color="secondary" size="small">
          Mi espacio
        </Button>
        <Button onClick={logout} size="small" color="secondary">
          Salir
        </Button>
      </Stack>
    );
  }
  return (
    <Stack direction="row" spacing={{ xs: 0.5, sm: 1 }} sx={{ alignItems: 'center' }}>
      <Button
        component={RouterLink}
        to="/acerca-del-modelo"
        color="secondary"
        size="small"
        sx={{ display: { xs: 'none', md: 'inline-flex' } }}
      >
        Acerca del modelo
      </Button>
      {pathname !== '/login' && (
        <Button component={RouterLink} to="/login" color="secondary" size="small">
          Entrar
        </Button>
      )}
      {pathname !== '/registro' && (
        <Button
          component={RouterLink}
          to="/registro"
          variant="contained"
          size="small"
          sx={{ display: { xs: 'none', sm: 'inline-flex' } }}
        >
          Crear cuenta
        </Button>
      )}
    </Stack>
  );
}

// Estructura de las páginas públicas: cabecera con la marca, contenido y pie con el aviso
export default function Layout({ children, maxWidth = 'md', fullBleed = false }) {
  return (
    <Box sx={{ minHeight: '100vh', display: 'flex', flexDirection: 'column', bgcolor: 'background.default' }}>
      <AppBar position="sticky" sx={{ borderBottom: 1, borderColor: 'divider' }}>
        <Container maxWidth="lg" disableGutters>
          <Toolbar sx={{ gap: 1, justifyContent: 'space-between', px: 2 }}>
            <BrandMark size={28} />
            <HeaderActions />
          </Toolbar>
        </Container>
      </AppBar>
      <Box component="main" sx={{ flexGrow: 1 }}>
        {fullBleed ? children : <Container maxWidth={maxWidth} sx={{ py: { xs: 3, md: 5 }, px: 2 }}>{children}</Container>}
      </Box>
      <Box component="footer" sx={{ borderTop: 1, borderColor: 'divider', bgcolor: 'background.paper' }}>
        <Container maxWidth="lg" sx={{ py: 3, px: 2 }}>
          <Stack spacing={2}>
            <DisclaimerNote />
            <Typography variant="caption" color="text.secondary">
              BreastGuard · Prototipo educativo de un proyecto escolar, no validado clínicamente. Solo datos
              públicos o sintéticos.
            </Typography>
          </Stack>
        </Container>
      </Box>
    </Box>
  );
}
