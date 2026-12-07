import { randomBytes } from 'node:crypto'
import { expect, test } from '@playwright/test'

function pdfFixture(): Buffer {
  const stream = '0.2 0.4 0.3 rg\n30 30 120 100 re f\n'
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R >>',
    '<< /Length ' + stream.length + ' >>\nstream\n' + stream + 'endstream',
  ]
  let data = '%PDF-1.4\n'
  const offsets = objects.map((content, index) => {
    const start = data.length
    data += (index + 1) + ' 0 obj\n' + content + '\nendobj\n'
    return start
  })
  const xref = data.length
  data += 'xref\n0 5\n0000000000 65535 f \n'
  data += offsets.map(start => String(start).padStart(10, '0') + ' 00000 n \n').join('')
  return Buffer.from(data + 'trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n' + xref + '\n%%EOF\n')
}

test('recovers a conflict and renders a stored PDF attachment', async ({ page }) => {
  const headers = { 'X-KL-Request': '1' }
  const response = await page.request.post('/api/auth/register', {
    headers, data: {
      username: 'browser_' + randomBytes(5).toString('hex'),
      password: randomBytes(24).toString('base64url'),
      display_name: '附件测试',
    },
  })
  expect(response.ok()).toBeTruthy()
  const created = await page.request.post('/api/documents', {
    headers, data: { title: '实验附件', body: '第一版' },
  })
  expect(created.ok()).toBeTruthy()
  const doc = await created.json()
  const path = '/api/documents/' + doc.id
  await page.goto('/documents/' + doc.id)
  await expect(page.getByLabel('文档标题')).toBeVisible()

  const update = await page.request.patch(path, {
    headers, data: { expected_revision: 1, body: '第二份服务器内容' },
  })
  expect(update.ok()).toBeTruthy()
  await page.locator('.cm-content').fill('本页的待合并草稿')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('文档已更新')
  await page.getByRole('button', { name: '查看服务器版本' }).click()
  const compare = page.getByRole('dialog', { name: '对比草稿与服务器版本' })
  await expect(compare.getByText('本页的待合并草稿')).toBeVisible()
  await expect(compare.getByText('第二份服务器内容')).toBeVisible()
  page.once('dialog', dialog => dialog.accept())
  await compare.getByRole('button', { name: '保存草稿为新版本' }).click()
  await expect(page.getByText(/r3 · 已同步/)).toBeVisible()
  await expect(page.locator('.preview-pane')).toContainText('本页的待合并草稿')

  await page.locator('.cm-content').fill('自动保存的内容')
  await expect(page.getByText(/r4 · 已同步/)).toBeVisible({ timeout: 8000 })

  await page.getByRole('button', { name: '附件', exact: true }).click()
  const attachments = page.getByRole('dialog', { name: '文档附件' })
  await attachments.locator('input[type=file]').setInputFiles({
    name: '演练.pdf', mimeType: 'application/pdf', buffer: pdfFixture(),
  })
  await attachments.getByRole('button', { name: /^演练\.pdf/ }).click()
  const canvas = attachments.getByLabel('PDF 第 1 页')
  await expect(canvas).toBeVisible()
  await expect.poll(() => canvas.evaluate((element: HTMLCanvasElement) => {
    const pixel = element.getContext('2d')?.getImageData(100, 180, 1, 1).data
    return Boolean(pixel && pixel[0] < 150 && pixel[1] < 160 && pixel[3] === 255)
  })).toBe(true)
  await attachments.getByRole('button', { name: '插入引用' }).click()
  await expect(page.locator('.preview-pane').getByRole('link', { name: '演练.pdf' })).toBeVisible()
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByText(/r5 · 已同步/)).toBeVisible()

  await page.goto('/api/docs')
  await expect(page.getByRole('heading', { name: 'Knowledge Lab', exact: false }).first()).toBeVisible()
})
