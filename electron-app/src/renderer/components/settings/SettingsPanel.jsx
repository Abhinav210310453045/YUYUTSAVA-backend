import React, { useEffect } from 'react'
import {
  ChartBar,
  ClockCounterClockwise,
  Cpu,
  Gear,
  HardDrives,
  Microphone,
  Palette,
  ShieldCheck,
  Wrench,
} from '@phosphor-icons/react'
import { useNav } from '../../nav/NavProvider'
import { useScrollRestore } from '../../nav/useViewState'
import ModelsSettings from '../models/ModelsSettings'
import { TabList } from '../ui'
import AppearanceSettings from './AppearanceSettings'
import { SaveBar, ServiceStatus } from './DaemonControls'
import GeneralSettings from './GeneralSettings'
import PermissionSettings from './PermissionSettings'
import { SubagentSettings, VoiceModeSettings } from './RuntimeToggles'
import { SchemaSections } from './schemaField'
import SetupStatus from './SetupStatus'
import { DEFAULT_TAB, sectionsFor, TABS, tabNamed } from './tabs'
import ToolsSettings from './ToolsSettings'
import UsageSettings from './UsageSettings'
import { useSettingsForm } from './useSettingsForm'
import WatchedDirsEditor from './WatchedDirsEditor'
import './settings.css'

const ICONS = {
  general: Gear,
  appearance: Palette,
  models: Cpu,
  voice: Microphone,
  agents: Wrench,
  memory: ClockCounterClockwise,
  permissions: ShieldCheck,
  usage: ChartBar,
  system: HardDrives,
}

const TAB_LIST = TABS.map(({ value, label }) => {
  const Icon = ICONS[value]
  return { value, label, icon: <Icon aria-hidden /> }
})

function TabBody({ tab, form }) {
  const sections = sectionsFor(tab, form.schema?.groups)
  const schema = (shown) => (
    <SchemaSections sections={shown} settings={form.settings} onChange={form.onChange} />
  )
  switch (tab) {
    case 'appearance':
      return <AppearanceSettings />
    case 'permissions':
      return <PermissionSettings />
    case 'usage':
      return <UsageSettings />
    case 'general':
      return (
        <>
          <GeneralSettings />
          {schema(sections)}
        </>
      )
    case 'models':
      return (
        <>
          <ModelsSettings />
          {schema(sections)}
        </>
      )
    case 'voice':
      return (
        <>
          <VoiceModeSettings />
          {schema(sections)}
        </>
      )
    case 'agents':
      return (
        <>
          {schema(sections.filter((s) => s.carved))}
          <SubagentSettings />
          {schema(sections.filter((s) => !s.carved))}
          <ToolsSettings />
        </>
      )
    case 'memory':
      return (
        <>
          {schema(sections)}
          <WatchedDirsEditor />
        </>
      )
    default:
      return (
        <>
          <ServiceStatus
            status={form.daemonStatus}
            busy={form.daemonBusy}
            onStart={form.startDaemon}
            onStop={form.stopDaemon}
            onRestart={form.restartDaemon}
          />
          <SetupStatus />
          {schema(sections)}
        </>
      )
  }
}

export default function SettingsPanel() {
  const form = useSettingsForm()
  const { replace, topRouteOf } = useNav()
  const tab = tabNamed(topRouteOf('settings').params.tab || DEFAULT_TAB)
  const scrollRef = useScrollRestore(!form.loading)

  // Each tab starts at its top, whichever was scrolled before it.
  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = 0
  }, [tab.value, scrollRef])

  return (
    <div className="settings">
      <div className="settings__tabs">
        <h1>Settings</h1>
        <TabList
          label="Settings"
          tabs={TAB_LIST}
          value={tab.value}
          onChange={(value) => replace({ tab: value })}
        />
      </div>
      <div className="settings__pane" ref={scrollRef} role="tabpanel" aria-label={tab.label}>
        <h2>{tab.label}</h2>
        <p>{tab.about}</p>
        {!form.loading && <TabBody tab={tab.value} form={form} />}
        <SaveBar form={form} />
      </div>
    </div>
  )
}
