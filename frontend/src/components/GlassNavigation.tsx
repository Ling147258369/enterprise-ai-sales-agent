import { useLayoutEffect, useRef, type ReactNode } from 'react';
import { Button, Tooltip } from 'antd';
import { Link } from 'react-router-dom';

export function GlassNavigation({ active, children }: { active: string; children: ReactNode }) {
  const container = useRef<HTMLDivElement>(null);
  const capsule = useRef<HTMLSpanElement>(null);

  useLayoutEffect(() => {
    const root = container.current!;
    const indicator = capsule.current!;
    const item = root.querySelector('.ant-menu-item-selected');
    let motion: Animation | undefined;
    function measure() {
      const target = item?.getBoundingClientRect();
      if (!target?.width) {
        indicator.hidden = true;
        return;
      }
      const bounds = root.getBoundingClientRect();
      const position = 'translate(' + (target.left - bounds.left) + 'px,' + (target.top - bounds.top) + 'px)';
      if (!indicator.hidden && indicator.style.transform !== position &&
          !matchMedia('(prefers-reduced-motion: reduce)').matches) {
        motion?.cancel();
        motion = indicator.firstElementChild?.animate?.(
          [{ scale: '1' }, { scale: '1 1.16', offset: .38 }, { scale: '1 .97', offset: .84 }, { scale: '1' }],
          { duration: 240, easing: 'ease-out' },
        );
      }
      indicator.style.transform = position;
      indicator.style.width = target.width + 'px';
      indicator.style.height = target.height + 'px';
      indicator.hidden = false;
    }
    measure();
    const observer = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(measure);
    observer?.observe(root);
    if (item) observer?.observe(item);
    return () => {
      observer?.disconnect();
      motion?.cancel();
    };
  }, [active]);

  return <div className="glass-navigation" ref={container}>
    <span className="glass-nav-capsule" ref={capsule} aria-hidden hidden><span /></span>
    {children}
  </div>;
}

type Shortcut = { label: string; icon: ReactNode } & ({ to: string } | { onClick: () => void; expanded?: boolean });

export function GlassDock({ shortcuts, active }: { shortcuts: Shortcut[]; active: string }) {
  return <nav aria-label="快捷操作" className="glass-dock glass-overlay">
    {shortcuts.map((item) => <Tooltip title={item.label} trigger={['hover', 'focus']} key={item.label}>
      {'to' in item
        ? <Link to={item.to} aria-label={item.label} aria-current={active === item.to ? 'page' : undefined}>{item.icon}</Link>
        : <Button type="text" aria-label={item.label} aria-expanded={item.expanded} icon={item.icon} onClick={item.onClick} />}
    </Tooltip>)}
  </nav>;
}
