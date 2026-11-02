import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { validateQuote } from '../../react/src/lib/bookingQuote.ts'

const { body, nowMs } = JSON.parse(readFileSync(process.argv[2], 'utf8'))
validateQuote(body, nowMs)
const { quoteToken, ...rest } = body
assert.throws(() => validateQuote({ ...rest, quote_token: quoteToken }, nowMs), /正式報價資料不完整/)
console.log('React quote consumer accepted FastAPI response and rejected quoteToken -> quote_token')
