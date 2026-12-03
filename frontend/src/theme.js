import { createTheme } from '@mui/material';

// Tema único de la app. Las páginas no definen colores, radios ni tipografía propios: todo sale
// de aquí para que claro y oscuro se vean coherentes.
//
// Identidad "rosa institucional": el magenta es la marca y las acciones; el azul marino, lo que
// se lee (títulos, navegación); los neutros son cálidos. Los niveles clínicos tienen colores
// sobrios y siempre van acompañados de texto, nunca solo de color.
const MAGENTA = '#A3245E';
const NAVY = '#1F3B57';

const FONT = '"Source Sans 3", system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif';

// Chips "suaves": fondo tenue y texto oscuro del mismo color, en lugar del relleno saturado
const SOFT_CHIP_COLORS = ['primary', 'secondary', 'success', 'warning', 'error', 'info'];

const theme = createTheme({
  // Variables CSS con el esquema del sistema operativo (prefers-color-scheme)
  cssVariables: true,
  colorSchemes: {
    light: {
      palette: {
        primary: { main: MAGENTA, light: '#C24D84', dark: '#7E1846', contrastText: '#FFFFFF' },
        secondary: { main: NAVY, light: '#3A5A7A', dark: '#142A40', contrastText: '#FFFFFF' },
        success: { main: '#2E7D5B', dark: '#1F5C42' },
        warning: { main: '#B26A00', dark: '#7A4800' },
        error: { main: '#C2362B', dark: '#8E231B' },
        info: { main: '#2F6690', dark: '#1F4A6B' },
        background: { default: '#FBF8F9', paper: '#FFFFFF' },
        divider: '#ECE3E7',
        text: { primary: '#1F2A37', secondary: '#5B6573' },
        // Fondos suaves de marca (portada, avisos, ítem activo)
        brand: { main: MAGENTA, soft: '#F7E4EC', softer: '#FCF3F7', ink: NAVY },
        // Niveles del reporte: atención, patrón benigno, no concluyente
        clinical: { attention: '#9A4A00', benign: '#1F6B5C', inconclusive: '#4A5868' },
        // Fondo de visores de ecografía y heatmap (las imágenes médicas se ven sobre negro)
        imaging: { main: '#000000', contrastText: '#FFFFFF' },
      },
    },
    dark: {
      palette: {
        primary: { main: '#E58BB2', light: '#F0B3CD', dark: '#C2477A', contrastText: '#2A0D1B' },
        secondary: { main: '#A9C1DA', light: '#C9D8E8', dark: '#7F9AB6', contrastText: '#0F1E2D' },
        success: { main: '#6CC39A', dark: '#4FA27D' },
        warning: { main: '#E3A54A', dark: '#C8862B' },
        error: { main: '#EF8A7F', dark: '#D96A5E' },
        info: { main: '#8AB8DE', dark: '#6A9BC4' },
        background: { default: '#14161B', paper: '#1C1F26' },
        divider: '#2C303A',
        text: { primary: '#ECEEF2', secondary: '#A8B0BC' },
        brand: { main: '#E58BB2', soft: '#3A2230', softer: '#261A21', ink: '#C9D8E8' },
        clinical: { attention: '#E3A54A', benign: '#6CC3AE', inconclusive: '#A8B4C2' },
        imaging: { main: '#000000', contrastText: '#FFFFFF' },
      },
    },
  },
  shape: { borderRadius: 10 },
  typography: {
    fontFamily: FONT,
    fontSize: 15,
    h1: { fontSize: '2.5rem', fontWeight: 700, lineHeight: 1.15, letterSpacing: '-0.015em' },
    h2: { fontSize: '2rem', fontWeight: 700, lineHeight: 1.2, letterSpacing: '-0.01em' },
    h3: { fontSize: '1.6rem', fontWeight: 700, lineHeight: 1.25 },
    h4: { fontSize: '1.75rem', fontWeight: 700, lineHeight: 1.25, letterSpacing: '-0.01em' },
    h5: { fontSize: '1.4rem', fontWeight: 700, lineHeight: 1.3 },
    h6: { fontSize: '1.1rem', fontWeight: 600, lineHeight: 1.35 },
    subtitle1: { fontWeight: 600 },
    subtitle2: { fontWeight: 600 },
    body1: { lineHeight: 1.55 },
    body2: { lineHeight: 1.55 },
    overline: { fontWeight: 700, letterSpacing: '0.08em', lineHeight: 2 },
    button: { textTransform: 'none', fontWeight: 600, letterSpacing: 0 },
  },
  components: {
    MuiCssBaseline: {
      styleOverrides: (t) => ({
        body: { WebkitFontSmoothing: 'antialiased' },
        // Títulos en marino: lo que se lee no compite con el color de las acciones
        'h1, h2, h3, h4, h5': { color: t.vars.palette.brand.ink },
        '::selection': { background: t.vars.palette.brand.soft },
        // Enlaces sin estilo propio (p. ej. RouterLink en tablas): color de marca, no el azul del
        // navegador. Los componentes de MUI tienen su propia clase, más específica
        'a:not([class])': {
          color: t.vars.palette.primary.main,
          fontWeight: 600,
          textDecoration: 'none',
          '&:hover': { textDecoration: 'underline' },
        },
      }),
    },
    MuiButton: {
      defaultProps: { disableElevation: true },
      styleOverrides: {
        root: { borderRadius: 8, paddingInline: 18, minHeight: 44 },
        sizeSmall: { minHeight: 36, paddingInline: 12 },
        // Contorno visible pero discreto: el color del botón al 45 %
        outlined: ({ ownerState, theme: t }) =>
          ownerState.color && ownerState.color !== 'inherit'
            ? { borderColor: `rgba(${t.vars.palette[ownerState.color].mainChannel} / 0.45)` }
            : {},
      },
    },
    MuiIconButton: { styleOverrides: { root: { borderRadius: 8 } } },
    MuiTextField: { defaultProps: { variant: 'outlined', fullWidth: true } },
    MuiOutlinedInput: {
      styleOverrides: {
        root: ({ theme: t }) => ({
          backgroundColor: t.vars.palette.background.paper,
          '&.Mui-focused .MuiOutlinedInput-notchedOutline': { borderWidth: 2 },
        }),
      },
    },
    MuiCard: { defaultProps: { variant: 'outlined' } },
    MuiPaper: {
      styleOverrides: {
        rounded: { borderRadius: 12 },
        // Tarjetas y paneles (elevación 1, la predeterminada): borde fino y una sombra apenas
        // perceptible; menús y diálogos conservan su sombra propia
        root: ({ ownerState, theme: t }) =>
          ownerState.variant === 'elevation' && ownerState.elevation === 1
            ? {
                boxShadow: '0 1px 2px rgba(31, 42, 55, 0.04)',
                border: `1px solid ${t.vars.palette.divider}`,
              }
            : ownerState.variant === 'outlined'
              ? { borderColor: t.vars.palette.divider }
              : {},
      },
    },
    MuiDialog: { styleOverrides: { paper: { borderRadius: 14 } } },
    MuiMenu: { styleOverrides: { paper: { borderRadius: 10 } } },
    MuiChip: {
      styleOverrides: {
        root: ({ ownerState, theme: t }) => ({
          borderRadius: 6,
          fontWeight: 600,
          ...(ownerState.variant !== 'outlined' && SOFT_CHIP_COLORS.includes(ownerState.color)
            ? {
                backgroundColor: `rgba(${t.vars.palette[ownerState.color].mainChannel} / 0.13)`,
                color: t.vars.palette[ownerState.color].dark,
                ...t.applyStyles('dark', { color: t.vars.palette[ownerState.color].main }),
              }
            : {}),
        }),
      },
    },
    MuiAlert: {
      styleOverrides: {
        root: { borderRadius: 10, alignItems: 'flex-start' },
        standard: ({ ownerState, theme: t }) => ({
          borderLeft: `4px solid ${t.vars.palette[ownerState.severity ?? 'info'].main}`,
        }),
      },
    },
    MuiAppBar: {
      defaultProps: { elevation: 0, color: 'inherit' },
      styleOverrides: {
        root: ({ theme: t }) => ({ backgroundColor: t.vars.palette.background.paper }),
      },
    },
    MuiTableHead: {
      styleOverrides: {
        root: ({ theme: t }) => ({
          '& .MuiTableCell-head': {
            backgroundColor: t.vars.palette.brand.softer,
            color: t.vars.palette.text.secondary,
            fontWeight: 600,
            fontSize: '0.8rem',
            textTransform: 'uppercase',
            letterSpacing: '0.04em',
          },
        }),
      },
    },
    MuiTableCell: {
      styleOverrides: { root: ({ theme: t }) => ({ borderColor: t.vars.palette.divider }) },
    },
    MuiTab: { styleOverrides: { root: { textTransform: 'none', fontWeight: 600, minHeight: 44 } } },
    MuiListItemButton: {
      styleOverrides: {
        root: ({ theme: t }) => ({
          borderRadius: 8,
          '&.Mui-selected': {
            backgroundColor: t.vars.palette.brand.soft,
            color: t.vars.palette.primary.dark,
            fontWeight: 600,
            ...t.applyStyles('dark', { color: t.vars.palette.primary.main }),
            '& .MuiListItemIcon-root': { color: 'inherit' },
          },
        }),
      },
    },
    MuiBottomNavigationAction: {
      styleOverrides: {
        root: ({ theme: t }) => ({
          minWidth: 0,
          paddingInline: 4,
          '&.Mui-selected': {
            // Indicador superior en el destino activo
            boxShadow: `inset 0 3px 0 ${t.vars.palette.primary.main}`,
          },
        }),
      },
    },
    MuiTooltip: { styleOverrides: { tooltip: { borderRadius: 8 } } },
    MuiLink: { defaultProps: { underline: 'hover' } },
  },
});

export default theme;
