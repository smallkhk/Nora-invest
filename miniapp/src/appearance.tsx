import React, {type CSSProperties} from 'react';
import {Check, Palette} from 'lucide-react';
import themes from './themes.json';

export const DEFAULT_THEME = themes[0];

export function getTheme(id?: string) {
  return themes.find(theme=>theme.id===id) || DEFAULT_THEME;
}

export function ThemeGallery({selected,saved,busy,onSelect,onSave,onReset}: {
  selected:string; saved:string; busy:boolean; onSelect:(id:string)=>void;
  onSave:()=>void; onReset:()=>void;
}) {
  return <section className="card appearance" aria-labelledby="appearance-title">
    <div className="section-head"><h2 id="appearance-title"><Palette size={18}/> Appearance</h2>
      <span className="theme-status">{getTheme(saved).name} active</span></div>
    <p className="muted">Tap to preview a theme. Save to apply it for everyone.</p>
    <div className="theme-grid">
      {themes.map(theme=><button key={theme.id} className="theme-option"
        aria-pressed={selected===theme.id} aria-label={theme.name} onClick={()=>onSelect(theme.id)}>
        <span className="theme-swatch" aria-hidden="true" style={{
          '--swatch-bg':theme.bg,'--swatch-surface':theme.panel,
          '--swatch-accent':theme.accent,'--swatch-light':theme.secondary,
        } as CSSProperties}>
          <span className="swatch-frame"><i/><i/><i/></span>
          {selected===theme.id&&<span className="swatch-check"><Check size={13}/></span>}
        </span>
        <b>{theme.name}</b><small>{theme.detail}</small>
      </button>)}
    </div>
    <div className="quick theme-actions">
      <button className="primary" disabled={busy||selected===saved} onClick={onSave}>Save theme</button>
      <button disabled={busy||selected===saved} onClick={onReset}>Reset preview</button>
    </div>
  </section>;
}

export function FloatingBackground(){
  return <div aria-hidden="true" className="market-atmosphere"><i/><i/><i/><span/><span/></div>;
}


export function FloatingObjects(){
  return <div className="hero-objects" aria-hidden="true">
    <span className="hero-orbit"/><span className="hero-orbit small"/>
    <span className="hero-prism"/><span className="hero-light"/><span className="hero-light small"/>
  </div>;
}
