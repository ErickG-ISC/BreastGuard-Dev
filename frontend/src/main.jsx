import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// Source Sans 3 (OFL), empaquetada con la app: sin Google Fonts ni peticiones a terceros
import '@fontsource/source-sans-3/latin-400.css'
import '@fontsource/source-sans-3/latin-600.css'
import '@fontsource/source-sans-3/latin-700.css'
import './index.css'
import App from './App.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
