package net.povstalec.sgjourney.common.sgjourney;

public final class InterfaceSignalRules
{
    private InterfaceSignalRules() {}

    public static int rotatingSymbol(int symbol, int totalSymbols, int segments)
    {
        return (symbol % (totalSymbols / segments)) + 1;
    }

    public static int rotatingSegment(int symbol, int totalSymbols, int segments)
    {
        return (symbol / (totalSymbols / segments) + 1) * 5;
    }

    public static int stopSymbol(int symbol)
    {
        return symbol % 12 + 1;
    }

    public static int stopSegment(int symbol, int totalSymbols, int segments)
    {
        return (symbol / (totalSymbols / segments) + 1) * 5;
    }

    public static int universeSymbol(int currentSymbol)
    {
        
        if(currentSymbol == -1)
        	return 0;
        
        return currentSymbol % 12 + 1;
    }

    public static int universeSegment(int rotation, int rotationThird)
    {
        return ((rotation / rotationThird) + 1) * 5;
    }

    public static int connection(boolean connected, boolean outgoing)
    {
        return connected ? (outgoing ? 15 : 7) : 0;
    }

    public static int iris(int progress, int maximum)
    {
        return Math.round(15 * (float) progress / maximum);
    }
}
