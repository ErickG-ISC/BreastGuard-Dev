import { Alert, Button, Link, Paper, Stack, TextField, Typography } from '@mui/material';
import { useState } from 'react';
import { Navigate, Link as RouterLink } from 'react-router-dom';
import { errorMessage } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { homeFor } from '../auth/roles';
import AuthFrame from '../components/AuthFrame';

export default function Login() {
  const { user, login } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  if (user) return <Navigate to={homeFor(user.role)} replace />;

  async function handleSubmit(event) {
    event.preventDefault();
    setError('');
    setSubmitting(true);
    try {
      await login(email, password);
    } catch (err) {
      setError(errorMessage(err, 'No se pudo iniciar sesión.'));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthFrame>
      <Paper component="form" onSubmit={handleSubmit} sx={{ p: { xs: 3, sm: 4 } }}>
        <Stack spacing={2}>
          <Stack spacing={0.5}>
            <Typography variant="h5" component="h1">
              Iniciar sesión
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Pacientes, médicas y administración entran por aquí.
            </Typography>
          </Stack>
          {error && <Alert severity="error">{error}</Alert>}
          <TextField
            label="Email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
            fullWidth
          />
          <TextField
            label="Contraseña"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            fullWidth
          />
          <Button type="submit" variant="contained" disabled={submitting} size="large">
            {submitting ? 'Entrando…' : 'Entrar'}
          </Button>
          <Typography variant="body2">
            ¿Aún no tienes cuenta?{' '}
            <Link component={RouterLink} to="/registro">
              Crea una
            </Link>
          </Typography>
        </Stack>
      </Paper>
    </AuthFrame>
  );
}
