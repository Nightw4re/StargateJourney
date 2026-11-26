package net.povstalec.sgjourney.common.sgjourney;

/** Outcomes of applying a variant crystal after the gate permission check. */
public final class GateVariantRules
{
    public static int action(boolean sameVariant, boolean knownVariant, boolean compatible)
    {
        if (sameVariant)
            return 1;
        if (knownVariant && !compatible)
            return 2;
        return 0;
    }

    public static int glyphStyle(boolean connected, boolean outgoing, boolean established, boolean dialing, boolean encoded)
    {
        if (connected)
        {
            if (outgoing)
                return encoded ? 3 : 4;
            return established ? 6 : 5;
        }
        if (dialing)
            return encoded ? 1 : 2;
        return 0;
    }

    public static int pegasusChevronPosition(int configuredChevron)
    {
        return 4 * configuredChevron;
    }

    public static boolean pegasusBootEncoded(int position, int numberOfSymbols)
    {
        return position < numberOfSymbols;
    }

    public static int pegasusBootProgress(int connectionTime, int multiplier)
    {
        return connectionTime / multiplier;
    }

    public static boolean encodingGlyph(boolean primaryOpen, int current, int symbol)
    {
        return primaryOpen && current == symbol;
    }

    public static boolean primaryChevronOpen(boolean movie, boolean moviePrimaryOpens, boolean connected, boolean open)
    {
        if (movie)
            return moviePrimaryOpens && connected;
        return open;
    }

    public static boolean movieSideOpen(boolean connected, boolean encoded, boolean primaryOpen, boolean atEnd, boolean selected)
    {
        if (connected && encoded)
            return true;
        if (!primaryOpen)
            return false;
        return atEnd ? encoded : selected;
    }

    public static boolean movieSideLowered(boolean open, boolean alternateLocking, boolean encoded)
    {
        return open || alternateLocking && encoded;
    }

    public static int currentChevron(int symbol, int length, int previous)
    {
        if (symbol == 0)
            return 0;
        if (length > 0 && symbol == previous)
            return length;
        return length + 1;
    }

    public static int stepSymbol(int current, int step, int max)
    {
        int next = current + step;
        if (next > max)
            return 0;
        if (next < 0)
            return max;
        return next;
    }

    public static boolean pegasusClockwise(int digit)
    {
        return (digit & 1) != 0;
    }

    public static boolean andromedaBestAnticlockwise(int start, int desired, int max)
    {
        if (desired < start)
            desired += max;
        return desired - start >= (max >> 1);
    }

    public static int afterWaitTick(int wait, int maximum)
    {
        if (wait >= maximum)
            return 0;
        return wait + 1;
    }

    public static boolean consumes(boolean creative, int action)
    {
        return !creative && action == 0;
    }
}
