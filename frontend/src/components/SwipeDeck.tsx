import { useEffect, useRef, useState } from 'react';
import type { PointerEvent } from 'react';
import { LeftOutlined, RightOutlined, UserOutlined } from '@ant-design/icons';
import { Avatar, Button, Empty, Space } from 'antd';
import { advanceSpring } from './spring';

export type TeamMember = { value: string; label: string };

const deckMotion = { follow: [900, 50], return: [280, 16], depth: [260, 22], throw: [70, 17], threshold: 110 } as const;

function useDeckMotion() {
  const stack = useRef<HTMLDivElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const flightCard = useRef<HTMLDivElement>(null);
  const frame = useRef(0);
  const motion = useRef({
    x: { position: 0, velocity: 0 }, y: { position: 0, velocity: 0 }, depth: { position: 0, velocity: 0 },
    flightX: { position: 0, velocity: 0 }, targetX: 0, targetY: 0, flightTarget: 0, flightY: 0,
    grabSign: 1, dragging: false, flightUntil: 0,
  });
  useEffect(() => () => cancelAnimationFrame(frame.current), []);

  function start() {
    if (frame.current) return;
    let previous = performance.now();
    const tick = (now: number) => {
      const state = motion.current;
      const elapsed = Math.max(0, Math.min(.03, (now - previous) / 1000));
      previous = now;
      const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
      const [k, c] = state.dragging ? deckMotion.follow : deckMotion.return;
      const hasFlight = state.flightUntil > now;
      for (let step = 0; step < 3; step++) {
        advanceSpring(state.x, state.targetX, k, c, elapsed / 3);
        advanceSpring(state.y, state.targetY, k, c, elapsed / 3);
        advanceSpring(state.depth, Math.min(1, Math.abs(state.x.position) / (deckMotion.threshold * 1.6)),
          ...deckMotion.depth, elapsed / 3);
        if (hasFlight) advanceSpring(state.flightX, state.flightTarget, ...deckMotion.throw, elapsed / 3);
      }
      const { position: x } = state.x;
      if (card.current) {
        card.current.style.transform = reduced ? '' : `translate(${x}px, ${state.y.position}px) rotate(${x * .065 * state.grabSign}deg)`;
      }
      stack.current?.style.setProperty('--deck-lift', reduced ? '0px' : (state.depth.position * 9) + 'px');
      if (flightCard.current) {
        flightCard.current.style.visibility = hasFlight && !reduced ? 'visible' : 'hidden';
        const fly = state.flightX.position;
        flightCard.current.style.transform = `translate(${fly}px, ${state.flightY}px) rotate(${fly * .065 * state.grabSign}deg)`;
        flightCard.current.style.opacity = String(Math.max(0, (state.flightUntil - now) / 420));
      }
      frame.current = hasFlight || [state.x, state.y, state.depth].some((spring) => spring.velocity !== 0)
        || state.x.position !== state.targetX || state.y.position !== state.targetY ? requestAnimationFrame(tick) : 0;
    };
    frame.current = requestAnimationFrame(tick);
  }
  return { stack, card, flightCard, motion, start };
}

export function SwipeDeck({ members, selectedMemberId, onSelect, counts }: {
  members: TeamMember[];
  selectedMemberId: string;
  onSelect: (id: string) => void;
  counts: (id: string) => { customers?: number; opportunities?: number; completion?: number };
}) {
  const [departing, setDeparting] = useState<TeamMember>();
  const [dragging, setDragging] = useState(false);
  const gesture = useRef<{ x: number; y: number; last: number; at: number; speed: number; pointer: number }>();
  const { stack, card, flightCard, motion, start } = useDeckMotion();
  const index = members.findIndex(({ value }) => value === selectedMemberId);
  const member = members[index];
  if (!member) return <Empty description="没有匹配的团队成员" />;
  function select(next: TeamMember | undefined, direction: number, velocity = 0) {
    if (!next || next.value === member.value) return;
    const state = motion.current;
    setDeparting(member);
    state.flightX = { position: state.x.position, velocity: direction * Math.max(1500, Math.abs(velocity)) };
    state.flightY = state.y.position;
    state.flightTarget = direction * Math.max((stack.current?.clientWidth ?? 300) + 180, Math.abs(state.x.position) + 420);
    state.flightUntil = performance.now() + 420;
    state.x = { position: 0, velocity: 0 };
    state.y = { position: 0, velocity: 0 };
    state.targetX = 0;
    state.targetY = 0;
    onSelect(next.value);
    start();
  }
  function finish(event: PointerEvent<HTMLDivElement>, allowSwipe: boolean) {
    const active = gesture.current;
    if (!active || active.pointer !== event.pointerId) return;
    gesture.current = undefined;
    motion.current.dragging = false;
    setDragging(false);
    const distance = event.clientX - active.x;
    const speed = performance.now() - active.at < 90 ? active.speed : 0;
    const direction = Math.sign(distance || speed);
    if (allowSwipe && (Math.abs(distance) > deckMotion.threshold || Math.abs(speed) > 700 && Math.sign(speed) === direction)) {
      select(members[index - direction], direction, speed);
    }
    motion.current.targetX = 0;
    motion.current.targetY = 0;
    start();
  }
  function content(item: TeamMember) {
    const { customers, opportunities, completion } = counts(item.value);
    return <>
      <Avatar size={54} icon={!item.label && <UserOutlined />}>{item.label.slice(0, 1)}</Avatar>
      <h3>{item.label}</h3>
      <p>直属销售团队 · 销售人员</p>
      <div className="member-card-stats">
        <span><strong>{customers ?? '—'}</strong>客户</span>
        <span><strong>{opportunities ?? '—'}</strong>进行中商机</span>
        <span><strong>{completion === undefined ? '—' : completion.toFixed(0) + '%'}</strong>月目标完成率</span>
      </div>
    </>;
  }
  return <div className="member-deck">
    <div ref={stack} className="member-deck-stack" data-depth={Math.min(3, members.length)}
      tabIndex={0} aria-label="团队成员卡片，使用左右方向键切换"
      onKeyDown={(event) => {
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        const delta = event.key === 'ArrowLeft' ? -1 : 1;
        select(members[index + delta], -delta);
      }}
      onPointerDown={(event) => {
        if (!event.isPrimary || event.button !== 0 || members.length <= 1) return;
        const box = event.currentTarget.getBoundingClientRect();
        gesture.current = { x: event.clientX, y: event.clientY, last: event.clientX, at: performance.now(),
          speed: 0, pointer: event.pointerId };
        motion.current.grabSign = event.clientY < box.top + box.height / 2 ? 1 : -1;
        motion.current.dragging = true;
        setDragging(true);
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        const active = gesture.current;
        if (!active || active.pointer !== event.pointerId) return;
        const now = performance.now();
        active.speed = .5 * active.speed + .5 * (event.clientX - active.last) * 1000 / Math.max(1, now - active.at);
        active.at = now;
        active.last = event.clientX;
        motion.current.targetX = event.clientX - active.x;
        motion.current.targetY = (event.clientY - active.y) * .6;
        start();
      }}
      onPointerUp={(event) => finish(event, true)}
      onPointerCancel={(event) => finish(event, false)}
      onLostPointerCapture={(event) => finish(event, false)}>
      <div ref={card} className="member-card" data-dragging={dragging}>
        <div key={member.value} className="member-card-content" aria-live="polite">{content(member)}</div>
      </div>
      {departing && <div ref={flightCard} className="member-card member-card-flight" aria-hidden="true">
        <div>{content(departing)}</div>
      </div>}
    </div>
    <Space className="member-deck-controls">
      <Button aria-label="上一位" icon={<LeftOutlined />} disabled={index === 0} onClick={() => select(members[index - 1], 1)} />
      <span>{index + 1} / {members.length}</span>
      <Button aria-label="下一位" icon={<RightOutlined />} disabled={index === members.length - 1}
        onClick={() => select(members[index + 1], -1)} />
    </Space>
    {members.length <= 12 && members.length > 1 && <div className="member-deck-dots">
      {members.map((item) => <button key={item.value} type="button" aria-label={item.label}
        aria-current={item.value === selectedMemberId} onClick={() => onSelect(item.value)} />)}
    </div>}
  </div>;
}
