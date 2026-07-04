import type { CSSProperties } from 'react'

type IconProps = {
  name: string
  className?: string
  size?: number
  fill?: boolean
  weight?: number
  style?: CSSProperties
}

/** Thin wrapper around Google Material Symbols so usage stays consistent. */
export function Icon({ name, className = '', size, fill, weight, style }: IconProps) {
  const VariationSettings = (fill: boolean) =>
    `'FILL' ${fill ? 1 : 0}, 'wght' ${weight ?? 400}, 'GRAD' 0, 'opsz' 24`
  return (
    <span
      aria-hidden
      className={`material-symbols-outlined ${className}`}
      style={{
        fontSize: size,
        fontVariationSettings: VariationSettings(!!fill),
        ...style,
      }}
    >
      {name}
    </span>
  )
}
