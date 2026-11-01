import React, { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Browser,
  File,
  Image as ImageIcon,
  Link,
  MusicNote,
  Note,
  Trash,
} from '@phosphor-icons/react'
import { listAllAttachments, listAllVisuals, listArtifacts, listSessions } from '../../api/client'
import { useNav } from '../../nav/NavProvider'
import { useScrollRestore, useViewState } from '../../nav/useViewState'
import { Confirm, PageShell, Row, Section, Segmented, Tile as Keycap, useMenu } from '../ui'
import ArtifactModal from './ArtifactModal'
import ArtifactPreview from './ArtifactPreview'
import { deleteDetail, deleteItem } from './deleting'
import { captionOf, FILTERS, shapeFeed, toFeed } from './feed'
import ItemMenu from './ItemMenu'
import VisualActions from './VisualActions'
import './ArtifactsPanel.css'

const POLL_MS = 15000
const ROW_ICONS = {
  page: Browser,
  image: ImageIcon,
  document: Note,
  sound: MusicNote,
  link: Link,
  file: File,
}

const shortDate = (seconds) =>
  new Date(seconds * 1000).toLocaleDateString([], { month: 'short', day: 'numeric' })

function Tile({ item, caption, onOpen, onDelete }) {
  const menu = useMenu()
  const [w, h] = item.shape
  return (
    <div
      className="art"
      data-type={item.type}
      data-menu={!!menu.at}
      style={{ '--w': w, '--h': h }}
      onContextMenu={menu.open}
    >
      <button type="button" className="art__open" onClick={() => onOpen(item)}>
        <div className="art__view">
          <ArtifactPreview item={item} />
        </div>
        <div className="art__cap">
          <b>{item.title}</b>
          <span>{caption}</span>
        </div>
      </button>
      <ItemMenu item={item} menu={menu} onOpen={onOpen} onDelete={onDelete} />
    </div>
  )
}

function Mosaic({ items, titles, onOpen, onDelete }) {
  return (
    <div className="art-grid">
      {items.map((item) => (
        <Tile
          key={item.id}
          item={item}
          caption={captionOf(item, titles)}
          onOpen={onOpen}
          onDelete={onDelete}
        />
      ))}
    </div>
  )
}

function OlderRow({ item, caption, onOpen, onDelete }) {
  const menu = useMenu()
  const Icon = ROW_ICONS[item.type]
  return (
    <div className="art-row" data-menu={!!menu.at} onContextMenu={menu.open}>
      <Row
        icon={<Icon aria-hidden />}
        title={item.title}
        detail={caption}
        meta={shortDate(item.created_ts)}
        onClick={() => onOpen(item)}
      />
      <ItemMenu item={item} menu={menu} onOpen={onOpen} onDelete={onDelete} />
    </div>
  )
}

function useFeed() {
  const [items, setItems] = useState(null)
  const [titles, setTitles] = useState({})

  const refresh = useCallback(() => {
    Promise.all([
      listArtifacts().catch(() => []),
      listAllAttachments().catch(() => []),
      listAllVisuals().catch(() => []),
      listSessions(null, 200).catch(() => []),
    ]).then(([artifacts, attachments, visuals, sessions]) => {
      setItems(toFeed({ artifacts, attachments, visuals }))
      setTitles(Object.fromEntries(sessions.map((s) => [s.thread_id, s.title])))
    })
  }, [])

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, POLL_MS)
    return () => clearInterval(timer)
  }, [refresh])

  return { items, titles, refresh }
}

function summary(count) {
  if (count === 0) return 'Nothing yet.'
  return `${count} thing${count === 1 ? '' : 's'} your agents have made for you.`
}

// Everything agents have made, from any chat or TODO, in one place.
export default function ArtifactsPanel() {
  const { params, push, pop, switchTab } = useNav()
  const { items, titles, refresh } = useFeed()
  const [filter, setFilter] = useViewState('filter', 'all')
  const [deleting, setDeleting] = useState(null)
  const scrollRef = useScrollRestore(items !== null)

  const shown = useMemo(
    () => (items || []).filter((item) => filter === 'all' || item.type === filter),
    [items, filter],
  )
  const { latest, week, earlier } = useMemo(() => shapeFeed(shown), [shown])

  // Which item is open big is a depth level, so the back arrow closes it exactly
  // like Esc does, and a reload reopens it.
  const openId = params.artifactId || params.visualId
  const open = (items || []).find((item) => item.id === openId) || null
  const onOpen = useCallback(
    (item) => push(item.visual ? { visualId: item.id } : { artifactId: item.id }),
    [push],
  )
  const onOpenChat = (threadId) => {
    pop()
    switchTab('chat', { resumeId: threadId })
  }
  const confirmDelete = async () => {
    await deleteItem(deleting)
    if (deleting.id === openId) pop()
    refresh()
  }

  return (
    <PageShell
      wide
      title="Artifacts"
      summary={items && summary(items.length)}
      scrollRef={scrollRef}
      actions={<Segmented label="Show" options={FILTERS} value={filter} onChange={setFilter} />}
    >
      {items && shown.length === 0 && (
        <p className="ui-empty">
          {filter === 'all'
            ? 'Charts, pages and files your agents make will show up here.'
            : 'Nothing of this kind yet.'}
        </p>
      )}
      {latest.length > 0 && (
        <Section>
          <Mosaic items={latest} titles={titles} onOpen={onOpen} onDelete={setDeleting} />
        </Section>
      )}
      {week.length > 0 && (
        <Section title="This week">
          <Mosaic items={week} titles={titles} onOpen={onOpen} onDelete={setDeleting} />
        </Section>
      )}
      {earlier.length > 0 && (
        <Section title="Earlier">
          {earlier.map((item) => (
            <OlderRow
              key={item.id}
              item={item}
              caption={captionOf(item, titles)}
              onOpen={onOpen}
              onDelete={setDeleting}
            />
          ))}
        </Section>
      )}

      <ArtifactModal
        attachment={open?.record || null}
        cardId={open?.cardId}
        caption={open ? captionOf(open, titles) : ''}
        onClose={pop}
        onOpenChat={open?.threadId ? () => onOpenChat(open.threadId) : null}
        extra={
          open && !open.visual ? (
            <Keycap
              variant="quiet"
              size="s"
              square
              aria-label="Delete this"
              onClick={() => setDeleting(open)}
            >
              <Trash aria-hidden />
            </Keycap>
          ) : null
        }
        actions={
          open?.visual ? (
            <VisualActions
              visual={open.record}
              onDeleted={() => {
                pop()
                refresh()
              }}
            />
          ) : null
        }
      />
      <Confirm
        open={!!deleting}
        title="Delete this for good?"
        detail={deleting ? deleteDetail(deleting) : ''}
        onConfirm={confirmDelete}
        onClose={() => setDeleting(null)}
      />
    </PageShell>
  )
}
