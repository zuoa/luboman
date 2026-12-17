import React from 'react';
import styles from './index.less';

interface PageHeaderProps {
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  badge?: React.ReactNode;
  extra?: React.ReactNode;
}

/**
 * 统一页头组件：建立清晰的单层标题层级，消除旧版 PageContainer 双重标题噪音。
 */
const PageHeader: React.FC<PageHeaderProps> = ({
  title,
  subtitle,
  badge,
  extra,
}) => (
  <header className={styles.header}>
    <div className={styles.left}>
      <div className={styles.titleRow}>
        <h1 className={styles.title}>{title}</h1>
        {badge ? <span className={styles.badge}>{badge}</span> : null}
      </div>
      {subtitle ? <p className={styles.subtitle}>{subtitle}</p> : null}
    </div>
    {extra ? <div className={styles.extra}>{extra}</div> : null}
  </header>
);

export default PageHeader;
