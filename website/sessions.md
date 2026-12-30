---
title: One sign-in, several Inference Sessions
description: Choose which prepaid balance pays for a Taskwell and see how model rates affect what each credit buys.
---

# One sign-in, several Inference Sessions

Your **User Session** is your sign-in to Taskwell. It gives you access to your
workspace and history. You can stay signed in while choosing which prepaid
balance pays for each piece of work.

An **Inference Session** connects Taskwell to an inference provider through
Clear402. Each has a Session API Key, one credit identity and its own balance.
The key can access several models when they accept that credit. Switching
models within the same Inference Session draws on the same balance.

For example, you might use Inference Credits for Qwen3 Coder through OpenRouter,
then select an ImagineIF Inference Session for a poem using Qwen3 8B on Boumster.
Only compatible models appear for the selected key. Switching sessions leaves
the other balance in its original credit.

## Choose what pays

1. Open **My Taskwells → Inference Sessions**. Paste a Credit Key and select
   **Review Credit Key**. A Credit Key carries spendable value. Keep it private.
2. Check the credit and amount. Choose **Create and fund Inference Session**
   for a new credit identity or **Confirm top-up** for a matching managed session.
3. Choose a Wizard. Taskwell automatically matches a single eligible balance.
   When several can pay, compare their rates and make a choice under **Pay with**.
4. Review the model, credit and charge limit. Select **Do a Taskwell with this
   Inference Session** and confirm. **Refresh Wizards and balances** checks
   current offers without making a purchase.

Use **View Inference Session** for details and closure.

## Revise with another Wizard

Open the version you want in **Taskwell History** and choose **Continue
Taskwell**. Choose **Wizard and model**, then **Pay with**. You can switch
between a working balance and an Inference Session, even for an older
fixed-price result or a balance that has since run out. Taskwell starts with the previous choice
when it can identify an eligible match. You can select a different model,
provider or funded session for each revision.

For example, draft a poem with Local Wizard using ImagineIF Credits. Then
choose Gemini Wizard and an Inference Credit balance to revise it. Check
the provider, rate and maximum charge before you approve. The selected
provider receives the original instructions if saved, the version you
opened and your requested changes. For a multi-step Taskwell, only its final
answer is shared along with the instructions. Only the selected balance pays
for the new answer. Each version keeps its own model, credit and usage details.

If a purchase is interrupted, resume it with the funding source that started
that revision. Reconnect the same external key if needed. A pending
purchase cannot switch sessions.

**New Taskwell** uses your separate Taskwell working balance. **Test Drive**
has its own guest workspace. Its Wizard choices use only the credits left in that visit.

Already using a Session API Key in Goose? Choose **Connect an external Inference
Session** to use that same balance. Spending in either app reduces what the
other can use. Refresh the balance before starting work. Manage that key's
funding and withdrawals through Clear402. Keep its Recovery Key private.

[See how Taskwell matches three Credit Keys to two Inference Sessions](milestone-007.md).

## Can I fund a session before a model accepts my credits?

Yes. For example, paste a **ClearCare** Credit Key under **Managed by Taskwell**
or **Available Credits**. Available Credits checks for a working balance first.
For ClearCare it opens the Inference Session review. Check the name,
amount and session limit before confirming. Taskwell checks Clear402’s funding catalogue and offers to create a session or top up
your existing ClearCare balance.

Under **Available Credits**, look for ClearCare in **Inference Session
balances** above the working balance selector. If no model accepts ClearCare
yet, you’ll see the balance without a Wizard for that credit. Refresh later to check for new models. To take your credits
back, choose **View Inference Session**, then **Close Inference Session and
collect change**. Collect and save the returned Credit Key before confirming
collection. Your other Inference Sessions stay open.

## How much work does a credit buy?

A provider can set three rates for each model and accepted credit. **Uncached
input** covers new prompt content, **cached input** covers tokens the provider
reports as reused, and **output** covers tokens the model generates. Each rate
is quoted in credits per million tokens. A lower cached rate can make repeated
context cheaper. A lower output rate makes longer answers cheaper.

In our Boumster example, the same Qwen3 8B model had free input in both
categories. For an answer with 2,000 output tokens, the two offers worked out
as follows.

| Credit | Credits per million output tokens | Charge for the answer |
| --- | ---: | ---: |
| Inference Credits | 500,000 | 1,000 |
| ImagineIF Credits | 5,000 | 10 |

One ImagineIF Credit bought **100 times as much output** under these offers.
That comparison tells you how much work each credit buys on this model.
It does not establish a 100-to-1 exchange rate between the credits.

### How the market feeds back into rates

The provider sets the purchasing power it offers. Buyers and sellers determine
what they are willing to pay for a credit. A more attractive offer can increase
demand for that credit, alongside factors such as supply and how many other
providers accept it.

If buyers pay more for a credit, the same answer can become more expensive
even when its credit charge stays constant. A provider could respond by
lowering the output rate, or discounting cached input to attract repeat work.
Those revised offers can influence demand again. This is a possible market
response. Taskwell displays provider terms and does no currency conversion.

[Explore which models each balance can fund](milestone-008.md).

## Create an image

In **Inference Sessions**, choose **Image Wizard**. It appears when Clear402
offers GPT Image 2 for your session and the available balance is between
5,000 Inference Credits and the provider's tender limit. If you just topped
up, select **Refresh Wizards and balances**.

Describe one image in up to 1,500 characters. For example, try “A neighbourhood
barbecue poster with hand-drawn vegetables and room for a date at the top.”
Review the selected balance and confirm the offer. A fixed image costs
**5,000 Inference Credits**. A metered offer displays its output rate and
a maximum of **5,000 Inference Credits**. For example, at 25 credits per
output token, 99 free input tokens and 196 output tokens cost **4,900 credits**.
A balance of 12,000 then has 7,100 left. Taskwell checks the charge against
the original rate and shows the token counts on the receipt. Clear402
sends your description to GPT Image 2 through OpenRouter. One purchase produces
one 1,024 × 1,024 PNG at the low quality setting.

Open **Taskwell History** to preview the image, see the charge and remaining
balance at purchase, and **Download PNG** within 24 hours. The download also
ends if you delete the version or it leaves history. Keep a local copy.
**Continue Taskwell** lets you edit the description and approve a new
image at the current offer. Only the revised text goes to the model, so the composition
can change.

If the result is unconfirmed, use **Resume saved inference request** with
the same Inference Session. Taskwell reuses the original purchase ID.
After the download expires, the receipt stays with the saved version.

## What happens when you leave?

| Action | What happens |
| --- | --- |
| Disconnect | Clears the details and external key in this tab. Managed sessions remain available to Wizards. The Inference Session remains open. Reloading also clears an external key. |
| Sign out | Ends your Taskwell User Session. Managed Inference Sessions remain available when you sign back in. Submitted work can still finish. |
| Close Inference Session and collect change | Permanently closes only the selected managed Inference Session and returns any remaining credits as a Credit Key. |

If interrupted, use **Resume funding**, **Resume top-up**, **Resume closure**
or **Resume saved inference request** for the original operation. You can
retrieve the same returned Credit Key until you confirm collection. Import it
once into your wallet and verify receipt before selecting **I have collected
my change**.
