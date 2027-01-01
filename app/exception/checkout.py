from app.exception.common import CodedError, ConflictError, ServiceError


class PaymentGatewayError(ServiceError):
    """The payment gateway (PayPal) couldn't be reached or refused the request (502). Raised before
    anything is committed, so nothing was created or charged."""
    status_code = 502
    code = "payment_gateway_unavailable"

class PaymentInProgressError(ConflictError):
    """PayPal hasn't said yet whether an earlier payment for the same thing went through (409)."""
    code = "payment_in_progress"

class PaymentNotApprovedError(ConflictError):
    """The fan hasn't approved the payment on PayPal yet, so nothing was charged (409)."""
    code = "payment_not_approved"

class CartItemError(CodedError):
    code = "checkout_error"

class InsufficientStockError(CartItemError):
    code = "insufficient_stock"

class ProductUnavailableError(CartItemError):
    """A product in the cart has been deactivated (soft-deleted) since it was added."""
    code = "product_unavailable"

class PaymentAmountMismatch(CartItemError):
    code = "amount_mismatch"

class AddressIdError(CartItemError):
    code = "address_not_found"

class UnsupportedGatewayError(CartItemError):
    code = "unsupported_gateway"

class TicketTypeNotFoundError(CartItemError):
    code = "ticket_type_not_found"

class WrongSaleMethodError(CartItemError):
    code = "wrong_sale_method"

class InsufficientTicketStockError(CartItemError):
    code = "sold_out"

class NotOnSaleError(CartItemError):
    code = "not_on_sale"

class LotteryEntryUnresolvedError(CartItemError):
    code = "lottery_entry_unresolved"

class TicketNotFoundError(CartItemError):
    """Ticket missing or not the caller's (one error, so ids of other users' tickets aren't confirmed)."""
    code = "ticket_not_found"

class TicketNotPayableError(CartItemError):
    """The ticket isn't an unpaid lottery win, or its payment deadline has passed."""
    code = "ticket_not_payable"
