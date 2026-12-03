import { Box, Button, Container, Grid, Paper, Stack, Typography } from '@mui/material';
import { Link as RouterLink } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { homeFor } from '../auth/roles';
import HeroIllustration from '../components/HeroIllustration';
import Layout from '../components/Layout';
import { AnalyzeIcon, BusinessIcon, DiaryIcon, PeopleIcon, ShareIcon, ShieldCheckIcon } from '../components/icons';

const ROLE_LABELS = {
  patient: 'Paciente',
  doctor: 'Médica',
  tenant_admin: 'Administración de la institución',
  platform_admin: 'Administración de la plataforma',
};

const AUDIENCES = [
  {
    icon: AnalyzeIcon,
    title: 'Para pacientes',
    items: [
      'Sube una ecografía y recibe un reporte en lenguaje claro, con las zonas que observó el modelo.',
      'Lleva tu diario de síntomas y haz tu autoexploración guiada.',
      'Comparte un paquete con tu médica con un código de un solo uso.',
    ],
  },
  {
    icon: PeopleIcon,
    title: 'Para médicas y médicos',
    items: [
      'Un panel con tus pacientes, los casos por revisar y los marcados para atención.',
      'El BI-RADS y la recomendación siempre los asigna la médica, no el modelo.',
      'Reporte en PDF y HL7 (simulado) de cada estudio revisado.',
    ],
  },
  {
    icon: BusinessIcon,
    title: 'Para instituciones',
    items: [
      'Los datos de cada institución están aislados en la base de datos, no solo en la pantalla.',
      'Personal por invitación, con roles y bitácora de accesos.',
      'La administración nunca ve datos clínicos.',
    ],
  },
];

const STEPS = [
  { icon: AnalyzeIcon, title: 'Sube tu ecografía', text: 'En JPG o PNG, tal como te la entrega la clínica.' },
  { icon: DiaryIcon, title: 'Lee tu reporte', text: 'Un resultado orientativo, con su nivel de confianza y qué hacer después.' },
  { icon: ShareIcon, title: 'Llévalo a tu médica', text: 'Ella revisa el estudio y decide. La herramienta solo acompaña.' },
];

function SignedIn({ user }) {
  return (
    <Container maxWidth="md" sx={{ py: { xs: 4, md: 8 }, px: 2 }}>
      <Paper sx={{ p: { xs: 3, md: 4 } }}>
        <Stack spacing={2}>
          <Typography variant="overline" color="primary">
            {ROLE_LABELS[user.role] ?? user.role}
          </Typography>
          <Typography variant="h4" component="h1">
            Te damos la bienvenida a BreastGuard
          </Typography>
          <Typography color="text.secondary">
            Tu sesión está iniciada{user.tenant_slug ? ` en ${user.tenant_slug}` : ''}.
          </Typography>
          <Button component={RouterLink} to={homeFor(user.role)} variant="contained" sx={{ alignSelf: 'start' }}>
            Ir a tu espacio
          </Button>
        </Stack>
      </Paper>
    </Container>
  );
}

export default function Home() {
  const { user } = useAuth();
  if (user) {
    return (
      <Layout fullBleed>
        <SignedIn user={user} />
      </Layout>
    );
  }

  return (
    <Layout fullBleed>
      {/* Hero */}
      <Box sx={{ bgcolor: 'brand.softer', borderBottom: 1, borderColor: 'divider' }}>
        <Container maxWidth="lg" sx={{ py: { xs: 5, md: 9 }, px: 2 }}>
          <Grid container spacing={{ xs: 4, md: 6 }} sx={{ alignItems: 'center' }}>
            <Grid size={{ xs: 12, md: 6 }}>
              <Stack spacing={2.5}>
                <Typography variant="overline" color="primary">
                  Detección temprana · Apoyo al diagnóstico
                </Typography>
                <Typography variant="h1" sx={{ fontSize: { xs: '2rem', md: '2.6rem' } }}>
                  Apoyo para la detección temprana del cáncer de mama, con tu médica al centro
                </Typography>
                <Typography color="text.secondary" sx={{ fontSize: '1.1rem', maxWidth: 560 }}>
                  BreastGuard reúne tus ecografías, tu diario de síntomas y tu autoexploración, y te ayuda a
                  compartirlos con tu médica. El análisis de la imagen es una orientación: la decisión siempre es
                  de un profesional.
                </Typography>
                <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} sx={{ pt: 1 }}>
                  <Button component={RouterLink} to="/registro" variant="contained" size="large">
                    Crear cuenta de paciente
                  </Button>
                  <Button component={RouterLink} to="/login" variant="outlined" color="secondary" size="large">
                    Ya tengo cuenta
                  </Button>
                </Stack>
              </Stack>
            </Grid>
            <Grid size={{ xs: 12, md: 6 }}>
              <Box sx={{ maxWidth: 520, mx: 'auto' }}>
                <HeroIllustration />
              </Box>
            </Grid>
          </Grid>
        </Container>
      </Box>

      {/* Para quién es */}
      <Container maxWidth="lg" sx={{ py: { xs: 5, md: 8 }, px: 2 }}>
        <Typography variant="h2" sx={{ fontSize: { xs: '1.6rem', md: '2rem' }, mb: 3 }}>
          Una sola herramienta, tres formas de usarla
        </Typography>
        <Grid container spacing={2.5}>
          {AUDIENCES.map(({ icon: Icon, title, items }) => (
            <Grid key={title} size={{ xs: 12, md: 4 }}>
              <Paper sx={{ p: 3, height: '100%' }}>
                <Box
                  sx={{
                    width: 44,
                    height: 44,
                    borderRadius: 2,
                    bgcolor: 'brand.soft',
                    color: 'primary.main',
                    display: 'grid',
                    placeItems: 'center',
                    mb: 2,
                  }}
                >
                  <Icon />
                </Box>
                <Typography variant="h6" component="h3" sx={{ mb: 1.5 }}>
                  {title}
                </Typography>
                <Stack component="ul" spacing={1} sx={{ m: 0, pl: 2.25 }}>
                  {items.map((item) => (
                    <Typography component="li" variant="body2" color="text.secondary" key={item}>
                      {item}
                    </Typography>
                  ))}
                </Stack>
              </Paper>
            </Grid>
          ))}
        </Grid>
      </Container>

      {/* Cómo funciona */}
      <Box sx={{ bgcolor: 'background.paper', borderTop: 1, borderBottom: 1, borderColor: 'divider' }}>
        <Container maxWidth="lg" sx={{ py: { xs: 5, md: 8 }, px: 2 }}>
          <Typography variant="h2" sx={{ fontSize: { xs: '1.6rem', md: '2rem' }, mb: 3 }}>
            Cómo funciona
          </Typography>
          <Grid container spacing={3}>
            {STEPS.map(({ icon: Icon, title, text }, index) => (
              <Grid key={title} size={{ xs: 12, md: 4 }}>
                <Stack direction="row" spacing={2}>
                  <Box
                    sx={{
                      flexShrink: 0,
                      width: 40,
                      height: 40,
                      borderRadius: '50%',
                      bgcolor: 'secondary.main',
                      color: 'secondary.contrastText',
                      display: 'grid',
                      placeItems: 'center',
                      fontWeight: 700,
                    }}
                  >
                    {index + 1}
                  </Box>
                  <Box>
                    <Stack direction="row" spacing={1} sx={{ alignItems: 'center', mb: 0.5 }}>
                      <Icon fontSize="small" sx={{ color: 'primary.main' }} />
                      <Typography variant="subtitle1" component="h3">
                        {title}
                      </Typography>
                    </Stack>
                    <Typography variant="body2" color="text.secondary">
                      {text}
                    </Typography>
                  </Box>
                </Stack>
              </Grid>
            ))}
          </Grid>
        </Container>
      </Box>

      {/* Confianza */}
      <Container maxWidth="lg" sx={{ py: { xs: 5, md: 7 }, px: 2 }}>
        <Grid container spacing={2.5}>
          {[
            ['Datos aislados por institución', 'Cada institución solo ve lo suyo; las reglas las aplica la base de datos.'],
            ['La médica decide', 'El modelo orienta y señala zonas; el diagnóstico y el BI-RADS son siempre de un profesional.'],
            ['Prototipo educativo', 'Proyecto escolar con datos públicos o sintéticos. No está validado clínicamente.'],
          ].map(([title, text]) => (
            <Grid key={title} size={{ xs: 12, md: 4 }}>
              <Stack direction="row" spacing={1.5}>
                <ShieldCheckIcon sx={{ color: 'primary.main', mt: '2px' }} />
                <Box>
                  <Typography variant="subtitle1" component="h3">
                    {title}
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    {text}
                  </Typography>
                </Box>
              </Stack>
            </Grid>
          ))}
        </Grid>
      </Container>
    </Layout>
  );
}
