package main

import (
	"strings"

	"go.mau.fi/whatsmeow/proto/waE2E"
	"google.golang.org/protobuf/reflect/protoreflect"
)

// What's kept of a message that was meant to disappear: that there was one, but not what it said.
const disappearing = "[disappearing message]"

func labelled(kind, text string) string {
	return strings.TrimSpace("[" + kind + "] " + strings.TrimSpace(text))
}

// words is what to save of a message, or "" if it's a reaction, a vote or a notice. Photos and files aren't downloaded.
func words(m *waE2E.Message) string {
	switch {
	case m == nil:
		return ""
	case m.GetConversation() != "":
		return strings.TrimSpace(m.GetConversation())
	case m.ExtendedTextMessage != nil:
		return strings.TrimSpace(m.ExtendedTextMessage.GetText())
	case m.ImageMessage != nil:
		return labelled("photo", m.ImageMessage.GetCaption())
	case m.VideoMessage != nil && m.VideoMessage.GetGifPlayback():
		return labelled("GIF", m.VideoMessage.GetCaption())
	case m.VideoMessage != nil:
		return labelled("video", m.VideoMessage.GetCaption())
	case m.PtvMessage != nil:
		return "[video message]"
	case m.AudioMessage != nil && m.AudioMessage.GetPTT():
		return "[voice message]"
	case m.AudioMessage != nil:
		return "[audio]"
	case m.DocumentMessage != nil:
		name := m.DocumentMessage.GetFileName()
		if caption := m.DocumentMessage.GetCaption(); caption != "" && caption != name {
			name = strings.TrimSpace(name + "\n" + caption)
		}
		return labelled("file", name)
	case m.StickerMessage != nil:
		return "[sticker]"
	case m.ContactMessage != nil:
		return labelled("contact", m.ContactMessage.GetDisplayName())
	case m.ContactsArrayMessage != nil:
		return "[contacts]"
	case m.LocationMessage != nil: // without the coordinates, which aboleth doesn't keep
		return labelled("location", m.LocationMessage.GetName())
	case m.LiveLocationMessage != nil:
		return "[live location]"
	}
	for _, poll := range []*waE2E.PollCreationMessage{m.PollCreationMessage, m.PollCreationMessageV2, m.PollCreationMessageV3} {
		if poll != nil {
			return labelled("poll", poll.GetName())
		}
	}
	return ""
}

// edited is what a message says instead of an earlier one, if that's what it is.
func edited(m *waE2E.Message) *waE2E.ProtocolMessage {
	if change := m.GetProtocolMessage(); change.GetType() == waE2E.ProtocolMessage_MESSAGE_EDIT && change.GetKey().GetID() != "" {
		return change
	}
	return nil
}

// disappears says whether a message has a time after which WhatsApp takes it away. Each kind notes that in the same place.
func disappears(m *waE2E.Message) bool {
	found := false
	m.ProtoReflect().Range(func(field protoreflect.FieldDescriptor, value protoreflect.Value) bool {
		if field.Kind() == protoreflect.MessageKind && !field.IsList() && !field.IsMap() {
			inner := value.Message()
			if about := inner.Descriptor().Fields().ByName("contextInfo"); about != nil && inner.Has(about) {
				if info, ok := inner.Get(about).Message().Interface().(*waE2E.ContextInfo); ok && info.GetExpiration() > 0 {
					found = true
				}
			}
		}
		return !found
	})
	return found
}
