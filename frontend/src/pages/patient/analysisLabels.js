// Textos y colores compartidos por las pantallas de análisis (lenguaje sencillo).
export const LEVEL_SEVERITY = {
  attention: 'warning',
  inconclusive: 'info',
  benign_pattern: 'info',
  no_findings: 'success',
};

// Color clínico de cada nivel (theme.js, palette.clinical); siempre acompañado de texto
export const LEVEL_TONE = {
  attention: 'clinical.attention',
  benign_pattern: 'clinical.benign',
  inconclusive: 'clinical.inconclusive',
  no_findings: 'clinical.benign',
};

export const CLASS_LABELS = {
  normal: 'Normal (estimación no validada)',
  benigno: 'Patrón compatible con una lesión benigna',
  maligno: 'Hallazgo que conviene revisar',
};

// Un resultado no concluyente nunca muestra la clase cruda (podría leerse como "todo bien")
export function resultLabel(analysis) {
  if (analysis.report.level === 'inconclusive') return 'No concluyente';
  return CLASS_LABELS[analysis.predicted_class] ?? analysis.report.summary;
}

export function formatDate(iso) {
  return new Date(iso).toLocaleString('es-MX', { dateStyle: 'medium', timeStyle: 'short' });
}
