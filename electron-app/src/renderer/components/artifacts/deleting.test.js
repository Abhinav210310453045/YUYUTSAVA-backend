import { describe, expect, it, vi } from 'vitest'
import { deleteArtifact, deleteTodoAttachment, deleteVisual } from '../../api/client'
import { deleteDetail, deleteItem } from './deleting'

vi.mock('../../api/client', () => ({
  artifactUrl: (url) => url,
  deleteArtifact: vi.fn(async () => {}),
  deleteTodoAttachment: vi.fn(async () => {}),
  deleteVisual: vi.fn(async () => {}),
}))

describe('deleteItem', () => {
  it('sends each thing back to where it was made', async () => {
    await deleteItem({ id: 'v1', visual: true })
    await deleteItem({ id: 'a1', cardId: 'c1' })
    await deleteItem({ id: 'r1' })
    expect(deleteVisual).toHaveBeenCalledWith('v1')
    expect(deleteTodoAttachment).toHaveBeenCalledWith('c1', 'a1')
    expect(deleteArtifact).toHaveBeenCalledWith('r1')
  })

  it('passes a failure on, so the question can stay open', async () => {
    deleteArtifact.mockRejectedValueOnce(new Error('no'))
    await expect(deleteItem({ id: 'r2' })).rejects.toThrow('no')
  })
})

describe('deleteDetail', () => {
  it('says what happens to each kind in plain words', () => {
    expect(deleteDetail({ visual: true })).toMatch(/everywhere/)
    expect(deleteDetail({ cardId: 'c1' })).toMatch(/TODO/)
    expect(deleteDetail({})).toMatch(/Chats/)
  })
})
