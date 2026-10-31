import React from 'react'

// Tabs down the side of a page. `tabs`: [{ value, label, icon }], icon optional.
export default function TabList({ label, tabs, value, onChange }) {
  return (
    <div className="ui-tabs" role="tablist" aria-label={label} aria-orientation="vertical">
      {tabs.map((tab) => (
        <button
          key={tab.value}
          type="button"
          role="tab"
          aria-selected={tab.value === value}
          onClick={() => onChange(tab.value)}
        >
          {tab.icon}
          {tab.label}
        </button>
      ))}
    </div>
  )
}
