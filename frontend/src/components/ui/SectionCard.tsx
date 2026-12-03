import React from 'react';
import { PanelHeader } from './PanelHeader';

export function SectionCard({
  icon,
  title,
  subtitle,
  right,
  children,
  className = '',
  bodyClassName = 'p-4',
}: {
  icon?: React.ReactNode;
  title?: string;
  subtitle?: string;
  right?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  bodyClassName?: string;
}) {
  return (
    <section className={`aeo-panel overflow-hidden ${className}`}>
      {title && <PanelHeader icon={icon} title={title} subtitle={subtitle} right={right} />}
      <div className={bodyClassName}>{children}</div>
    </section>
  );
}
