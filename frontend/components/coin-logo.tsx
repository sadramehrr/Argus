"use client";

export function CoinLogo({ id }: { id: number }) {
  return <img className="crypto-logo" width={64} height={64} alt="" decoding="async"
    referrerPolicy="no-referrer" src={`https://s2.coinmarketcap.com/static/img/coins/64x64/${id}.png`}
    onError={event => { event.currentTarget.hidden = true; }} />;
}
