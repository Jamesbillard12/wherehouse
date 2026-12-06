import { completeDropbox } from '@wherehouse/api-client'
import { type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { StatusMessage } from '@/components/wherehouse/StateDisplay'
import { message } from '@/shared/utils/errors'

export function DropboxConnectDialog({ authorization, token, onClose, onConnected }: {
  authorization: { authorization_url: string; state: string }
  token: string
  onClose: () => void
  onConnected: () => void
}) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const code = String(new FormData(event.currentTarget).get('code') ?? '').trim()
    if (!code || pending) return
    setPending(true)
    try {
      await completeDropbox(token, authorization.state, code)
      onConnected()
    } catch (reason) {
      setError(message(reason))
    } finally {
      setPending(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !pending) onClose() }}>
      <DialogContent showCloseButton={!pending}>
        <DialogHeader>
          <DialogTitle>Connect Dropbox</DialogTitle>
          <DialogDescription>Approve WhereHouse in Dropbox, then paste the authorization code here.</DialogDescription>
        </DialogHeader>
        <a href={authorization.authorization_url} target="_blank" rel="noreferrer">Open Dropbox in a new tab</a>
        <form className="grid gap-4" onSubmit={(event) => void submit(event)}>
          <label className="grid gap-2">
            Authorization code
            <Input autoComplete="off" maxLength={2048} name="code" required spellCheck={false} disabled={pending || Boolean(error)} />
          </label>
          {error && <StatusMessage tone="error">{error} Close this dialog and start the connection again.</StatusMessage>}
          <DialogFooter>
            <Button disabled={pending} onClick={onClose} type="button" variant="outline">Close</Button>
            <Button disabled={Boolean(error)} pending={pending} type="submit">Connect Dropbox</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
