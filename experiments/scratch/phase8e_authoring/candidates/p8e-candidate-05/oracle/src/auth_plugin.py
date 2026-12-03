"""Authentication plugin."""
class AuthPlugin:
    def __init__(self, valid_tokens: dict):
        self.valid_tokens = valid_tokens

    def execute(self, ctx):
        token = ctx.get("auth_token")
        if token in self.valid_tokens:
            user = self.valid_tokens[token]
            ctx.set("authenticated_user", user)
            ctx.push_undo(lambda: ctx.set("authenticated_user", None))
        else:
            raise PermissionError("Invalid auth token")
