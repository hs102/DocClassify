# Upload widget: design

Status: proposed, not built.

The widget tells people they chose the wrong document while they are still on the upload page. It is added to a file field the business already has. Their form keeps working as before, with or without us.

## Adding it

On the page:

```html
<script src="https://docclassify.example/widget.js" defer></script>
<input type="file" name="payslip" data-docclassify="salary_slip" data-token-url="/docclassify-token">
```

On their server, one small route at `/docclassify-token`. It checks that the person is signed in, calls our `POST /v1/widget-tokens` with the API key, and returns the token.

The route is needed because anything in a page can be copied. With the API key in the page, a stranger could use up the business's checks. A token is safe to hand out: it lasts 15 minutes, works for one document type and one website address, and allows 10 checks.

## What the person sees

| Result | Message | Can they continue? |
|---|---|---|
| Checking | "Checking your document" | Yes, they never have to wait |
| Match | "Looks right" | Yes |
| Needs review | Nothing that sounds like an error: "Added" | Yes |
| No match | The reason, with "Choose another file" and "Use it anyway" | Yes, after choosing |
| Our service fails or is slow (10 seconds) | Nothing | Yes |

In shadow mode the person sees nothing at all.

## What the business gets

- A `docclassify:result` event on the field, for their own scripts.
- The check's id in a hidden form field, and `GET /v1/checks/{id}` for their server to read the verdict and whether the person chose "Use it anyway". The page itself can be tampered with, so their server should not trust it.
- One colour (`data-color`), light or dark, and their own wording for each message. Their page's styles cannot break the widget, and ours cannot leak into their page.

## Rules it must keep

- A failure on our side never stops an upload.
- Works with a keyboard and a screen reader, and on phones.
- The file goes straight from the browser to us, is checked and is not kept. Their privacy notice has to mention that.
- Widget checks count towards the monthly limit and appear as their own source on the usage page.

## Not in the first version

Blocking uploads, several files in one field, other languages built in, and ready-made React or Vue packages.

## Build order

1. Tokens and the check route for browsers, limited to the website address in the token.
2. Reading a check by id.
3. The script, with a demo page.
4. A page in the console with the code to copy.
5. Tests, including a stolen token, an expired one, the wrong website and our service being down.
