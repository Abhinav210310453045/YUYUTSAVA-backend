// What tells the board's three drag species apart.
export const OBJECTIVE_DND = 'application/x-yy-objective'
export const NOTE_DND = 'application/x-yy-note'

export const hasFiles = (e) => Array.from(e.dataTransfer?.types || []).includes('Files')
export const hasType = (e, t) => Array.from(e.dataTransfer?.types || []).includes(t)
