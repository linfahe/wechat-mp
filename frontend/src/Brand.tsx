import mark from './mark.svg'

export function Brand() {
  return (
    <span className="brand">
      <img src={mark} width={34} height={34} alt="" />
      微信公众号工作台
    </span>
  )
}
