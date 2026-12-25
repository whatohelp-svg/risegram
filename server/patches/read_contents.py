"""Skip unused response hydration after channel read acknowledgements."""
from pathlib import Path

path = Path("internal/store/postgres/channel_read.go")
source = path.read_text()
start = source.index("func (s *ChannelStore) ReadChannelMessageContents(")
a = source.index("\tif err := s.populateChannelMessageReplies(", start)
b = source.index("\tif err := tx.Commit(ctx)", a)
calls = source[a:b]
assert calls.count("populateChannelMessagesReactions(") == 1
assert calls.count("populateChannelMessageReplies(") == 1
# The RPC sends IDs only unless it also has to broadcast cleared reactions.
# Keep membership, visibility, mention and reaction mutations in the transaction.
source = source[:a] + "\tif len(cleared) > 0 {\n" + "".join(
    "\t" + line for line in calls.splitlines(keepends=True)) + "\t}\n" + source[b:]
path.write_text(source)
