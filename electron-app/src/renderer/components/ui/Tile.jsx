import React, { forwardRef } from 'react'

// Every button in the app. `variant`: tile, primary (one per view) or quiet (dense
// rows). `size`: s, m or l. `square` is for a lone icon, and needs an aria-label.
const Tile = forwardRef(function Tile(
  { variant = 'tile', size = 'm', square = false, className = '', type = 'button', ...rest },
  ref,
) {
  const classes = [
    'ui-tile',
    variant !== 'tile' && `ui-tile--${variant}`,
    size !== 'm' && `ui-tile--${size}`,
    square && 'ui-tile--square',
    className,
  ]
  return <button ref={ref} type={type} className={classes.filter(Boolean).join(' ')} {...rest} />
})

export default Tile
