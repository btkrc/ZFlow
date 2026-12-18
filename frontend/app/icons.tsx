const paths={
 terminal:'M3 4h18v16H3z M15 4v16 M3 14l4-4 3 2 5-6',
 research:'M4 17V8m5 9V4m5 13v-6m5 6V6M3 21h18',
 system:'M3 12h4l3-8 4 16 3-8h4',
 sun:'M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',
 moon:'M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11Z',
 down:'M6 9l6 6 6-6',close:'M5 5l14 14M19 5 5 19',
 manage:'M3 6h11m4 0h3M3 12h4m4 0h10M3 18h9m4 0h5M14 4v4M7 10v4M12 16v4',
 play:'M6 4v16l13-8Z',pause:'M8 5v14M16 5v14',back:'M18 5l-9 7 9 7ZM5 5v14',next:'M6 5l9 7-9 7ZM19 5v14',
 clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 6v6l4 2',
 heat:'M3 6h11m4 0h3M3 10h4m4 0h10M3 14h12m3 0h3M3 18h6m3 0h9',
 line:'M3 4v16h18M5 14l5-5 4 3 6-7',
 book:'M4 4h16v16H4zM8 4v16m4-11h4m-4 5h4',
 expand:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5',
 refresh:'M20 9A8 8 0 1 0 20 15M20 4v5h-5',
 plus:'M4 12h16M12 4v16',minus:'M4 12h16',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
}
export type Glyph=keyof typeof paths
export function Icon({name,size=17}:{name:Glyph,size?:number}){
 return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]}/></svg>
}
export function Logo(){
 return <div className="logo flex items-center gap-2"><svg width="33" height="31" viewBox="0 0 34 32" aria-hidden="true"><path fill="var(--accent)" d="M5 3H33L28 10H0ZM12 13H25L19 20H6Z M6 23H34L29 30H1Z"/></svg>ZFlow</div>
}
