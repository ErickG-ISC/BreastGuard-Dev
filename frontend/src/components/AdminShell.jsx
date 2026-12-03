import {
  AppBar,
  Box,
  Container,
  Divider,
  Drawer,
  IconButton,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Toolbar,
  useMediaQuery,
} from '@mui/material';
import { useState } from 'react';
import { Link as RouterLink, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import BrandMark from './BrandMark';
import { LogoutIcon, MoreIcon } from './icons';

const DRAWER_WIDTH = 260;

// Estructura de las pantallas de administración (wireframe D04): barra lateral fija en
// escritorio y cajón con botón de menú en móvil. `items`: [{ label, to, icon, exact?, also? }]:
// `exact` evita que /medico quede activo en /medico/importar; `also`, rutas hijas que sí cuentan.
function isSelected(item, pathname) {
  if (pathname === item.to) return true;
  if ((item.also ?? []).some((p) => pathname.startsWith(p))) return true;
  return !item.exact && pathname.startsWith(`${item.to}/`);
}

export default function AdminShell({ title, items, navLabel = 'Administración' }) {
  const { logout } = useAuth();
  const { pathname } = useLocation();
  const desktop = useMediaQuery((theme) => theme.breakpoints.up('md'));
  const [open, setOpen] = useState(false);

  const nav = (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <Toolbar sx={{ minHeight: 72 }}>
        <BrandMark size={30} caption={title} to={items[0]?.to ?? '/'} />
      </Toolbar>
      <Divider />
      <List component="nav" aria-label={navLabel}>
        {items.map(({ label, to, icon: Icon, ...item }) => (
          <ListItemButton
            key={to}
            component={RouterLink}
            to={to}
            selected={isSelected({ to, ...item }, pathname)}
            onClick={() => setOpen(false)}
            sx={{ mx: 1 }}
          >
            <ListItemIcon sx={{ minWidth: 40 }}>
              <Icon />
            </ListItemIcon>
            <ListItemText primary={label} />
          </ListItemButton>
        ))}
      </List>
      <Box sx={{ flexGrow: 1 }} />
      <List>
        <ListItemButton onClick={logout} sx={{ mx: 1 }}>
          <ListItemIcon sx={{ minWidth: 40 }}>
            <LogoutIcon />
          </ListItemIcon>
          <ListItemText primary="Salir" />
        </ListItemButton>
      </List>
    </Box>
  );

  return (
    <Box sx={{ display: 'flex', minHeight: '100vh', bgcolor: 'background.default' }}>
      {desktop ? (
        <Drawer
          variant="permanent"
          sx={{ width: DRAWER_WIDTH, flexShrink: 0, '& .MuiDrawer-paper': { width: DRAWER_WIDTH } }}
        >
          {nav}
        </Drawer>
      ) : (
        <Drawer open={open} onClose={() => setOpen(false)} sx={{ '& .MuiDrawer-paper': { width: DRAWER_WIDTH } }}>
          {nav}
        </Drawer>
      )}
      <Box sx={{ flexGrow: 1, minWidth: 0 }}>
        {!desktop && (
          <AppBar position="sticky" sx={{ borderBottom: 1, borderColor: 'divider' }}>
            <Toolbar sx={{ gap: 1 }}>
              <IconButton edge="start" aria-label="Abrir menú" onClick={() => setOpen(true)}>
                <MoreIcon />
              </IconButton>
              <BrandMark size={26} caption={title} to={items[0]?.to ?? '/'} />
            </Toolbar>
          </AppBar>
        )}
        <Container component="main" maxWidth="lg" sx={{ py: 3, px: 2 }}>
          <Outlet />
        </Container>
      </Box>
    </Box>
  );
}
