// The web search keys the setup wizard asks for: the catalog's own, so a search
// service added there is asked about here.
export const searchKeys = (schema) =>
  (schema?.groups || [])
    .filter((group) => group.name === 'Search')
    .flatMap((group) => group.vars.filter((field) => field.secret))
